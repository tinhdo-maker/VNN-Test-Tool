"""Auto Swap Picker: điều phối qua Google Apps Script, lập kế hoạch, gán như tab Assign."""
import json
import socket
import urllib.request
from datetime import datetime, timedelta

from . import api, assign
from .calc import compute_zones
from .fetcher import Cache, run_refresh

CYCLE_SEC = 450          # cân người mỗi 7.5 phút


def call(url, key, action, whs, email, **extra):
    body = dict(extra, key=key, action=action, whs=whs, email=email, id=f"{email}|{socket.gethostname()}")
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "text/plain"})
    with urllib.request.urlopen(req, timeout=40) as r:
        res = json.loads(r.read().decode())
    if res.get("error"):
        raise RuntimeError(res["error"])
    return res


def in_blackout(now, shifts):
    """7.5 phút đầu ca, và 7.5 phút đầu mỗi giờ (danh sách picker lúc đó chưa đủ)."""
    if now.minute * 60 + now.second < CYCLE_SEC:
        return True
    for t in filter(None, (x.strip() for x in shifts.split(","))):
        h, m = map(int, t.split(":"))
        start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if timedelta(0) <= now - start < timedelta(seconds=CYCLE_SEC):
            return True
    return False


def zones_of(snap, cfg, g, pickers):
    raw = snap["raw"].get(g["id"], {"flow": {}, "dyn": {}})
    return compute_zones(raw["flow"], raw["dyn"], pickers, g["thr_flow"], g["thr_dyn"], cfg["factor"] or 20, cfg["mode"])


def out_of_work(snap, cfg, g):
    """Tất cả zone của nhóm đều đỏ (không còn zone xanh hay No Picker)."""
    zs = zones_of(snap, cfg, g, snap["pickers"].get(g["id"], {}))
    return bool(zs) and all(z.state == "red" for z in zs)


def priority(groups, src, dst):
    """Cùng nhóm với zone nguồn trước, sau đó theo thứ tự nhóm; zone ngoài nhóm xếp cuối."""
    idx = next((i for i, g in enumerate(groups) if dst in g), len(groups))
    return (not any(src in g and dst in g for g in groups), idx)


def plan(snap, cfg, conf, recent, prev_red):
    """Trả (moves, red_hiện_tại). Chỉ chuyển trong cùng nhóm; zone phải đỏ 2 lượt liền."""
    moves, red_now, used = [], set(), set(recent)
    factor = cfg["factor"] or 20
    block, no_zones = set(conf.get("no_pickers", [])), set(conf.get("no_zones", []))
    limit, order = conf.get("max", 3), [g["zones"] for g in conf.get("groups", [])]
    for g in (g for g in cfg["groups"] if g["kind"] != "total"):
        pk = {z: {"p": v["p"], "list": list(v["list"])} for z, v in snap["pickers"].get(g["id"], {}).items()}
        cot = {t["zone"]: t["flow"] / factor + t["dyn"] for t in snap["cot"].get(g["id"], {}).get("top", [])}
        views = zones_of(snap, cfg, g, pk)
        red = [v.zone for v in views if v.state == "red" and v.zone not in no_zones]
        red_now |= {(g["id"], z) for z in red}
        for src in red:
            while len(moves) < limit and (g["id"], src) in prev_red:
                now = {v.zone: v for v in zones_of(snap, cfg, g, pk)}
                s = now.get(src)
                if not s or s.state != "red" or (s.work > 0 and s.pickers <= 1):
                    break
                who = next((p for p in pk[src]["list"] if p["n"] == 1 and p["email"] not in block and p["email"] not in used), None)
                if not who:
                    break
                dst = None
                targets = [v for v in now.values() if v.state != "red" and v.work > 0 and v.zone not in no_zones]
                for v in sorted(targets, key=lambda v: (priority(order, src, v.zone), v.state != "no_picker", -cot.get(v.zone, 0), -v.work)):
                    trial = dict(pk, **{v.zone: {"p": v.pickers + 1, "list": []}})
                    after = next(x for x in zones_of(snap, cfg, g, trial) if x.zone == v.zone)
                    if v.state == "no_picker" or after.state == "green":
                        dst = v.zone
                        break
                if not dst:
                    break
                pk[src]["p"] -= 1
                pk[src]["list"].remove(who)
                d = pk.setdefault(dst, {"p": 0.0, "list": []})
                d["p"] += 1
                used.add(who["email"])
                moves.append({"picker": who["email"], "group": g, "src": src, "dst": dst})
    return moves, red_now


def do_move(session, whs, cfg, cache, m):
    """Đọc lại picker rồi gán bằng đúng luồng của tab Assign. Trả 'OK' hoặc lý do."""
    old = cache.zones[m["picker"]][1]
    uid = cache.ops[m["picker"]]
    cur = api.picker_skill(session, uid)
    if session.whs != whs:
        return "Bỏ qua: đã đổi kho"
    if cur["zones"] != [m["src"]] or any(set(cur.get(k) or []) != set(old.get(k) or []) for k in ("flow", "dyn")):
        return "Bỏ qua: zone/rule vừa thay đổi"
    typ = "both" if cur.get("flow") and cur.get("dyn") else "flow" if cur.get("flow") else "dynamic"
    g, errors = m["group"], []
    req = {"zones": [m["dst"]], "type": typ, "raw": str(uid),
           "wave": {"name": g["name"], "dyn_ids": g["dyn_groups"], "flow_ids": g["flow_groups"], "channels": g["channels"]},
           "clusters": cfg["catalog"].get("clusters", {}), "rule_id": cfg["picker_skill_rule_id"],
           "operator_email": cfg.get("operator_email") or session.user_email}
    ctx = assign.Ctx(lambda lvl, text: errors.append(text) if lvl in ("err", "warn") else None, lambda *_: None)
    assign.run_assign(session, req, ctx)
    if api.picker_skill(session, uid)["zones"] == [m["dst"]]:
        return "OK"
    return "Lỗi: " + ("; ".join(errors)[:200] or "WMS chưa đổi zone")


def run_cycle(session, whs, cfg, opt, ops, prev_red, progress):
    """1 nhịp (gọi mỗi phút để giữ quyền điều phối). Trả dict cho giao diện."""
    email = cfg.get("user_email") or session.user_email
    srv = lambda action, **kw: call(opt["url"], opt["key"], action, whs, email, **kw)
    st = srv("lease")
    res = {"conf": st["conf"], "red": prev_red, "lines": []}
    if not st["leader"]:
        return dict(res, status=f"{st['holder']} đang điều phối", red=set())
    wait = CYCLE_SEC - st["since_run"]
    shifts = st["conf"].get("shifts") or ["06:00,14:00,22:00"] * 7
    if in_blackout(datetime.now(), shifts[datetime.now().weekday()]) or wait > 0:
        return dict(res, status=f"Máy này đang điều phối ({email}), chờ lượt cân kế tiếp")
    cache = Cache(ops)
    snap = run_refresh(session, whs, cfg, cache, progress)
    if any(w.startswith(("Flow ", "Dynamics ", "Picker")) and ":" in w for w in snap["warnings"]):
        return dict(res, status="Dữ liệu lấy thiếu, bỏ qua lượt này")
    st = srv("run")
    moves, res["red"] = plan(snap, cfg, st["conf"], st["recent"], prev_red)
    for m in moves:
        text = f"{datetime.now():%H:%M} {m['picker']} [{m['group']['name']}] {m['src']} → {m['dst']}"
        if opt["dry"]:
            res["lines"].append("Gợi ý: " + text)
            continue
        if not srv("lease")["leader"] or session.whs != whs:
            break
        try:
            result = do_move(session, whs, cfg, cache, m)
        except Exception as e:  # noqa: BLE001
            result = f"Lỗi: {e}"
        res["lines"].append(f"{text}: {result}")
        if not result.startswith("Bỏ qua"):
            srv("log", picker=m["picker"], group=m["group"]["name"], src=m["src"], dst=m["dst"], result=result)
    return dict(res, status=f"Máy này đang điều phối ({email}), vừa cân xong: {len(moves)} lượt")
