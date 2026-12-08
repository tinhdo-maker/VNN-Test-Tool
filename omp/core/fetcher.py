"""Một lượt làm mới dữ liệu. Chỉ gọi API đọc; trả snapshot (dict thuần)."""
import time
from datetime import datetime

from . import api, cot as cotmod
from .session import RateLimited, WmsError


def member_of(info, g):
    """Picker thuộc nhóm g khi Flow Pick group hoặc Dynamic Wave group trong Picker Skill của họ nằm trong nhóm."""
    return bool(set(info.get("flow") or []) & set(g["flow_groups"]) or set(info.get("dyn") or []) & set(g["dyn_groups"]))


def _ids(info):
    return {("Flow", x) for x in info.get("flow") or []} | {("Dyn", x) for x in info.get("dyn") or []}


def _group_ids(g):
    return {("Flow", x) for x in g["flow_groups"]} | {("Dyn", x) for x in g["dyn_groups"]}


def classify(info, groups, min_share=0.5):
    """Nhóm gần nhất: nhóm có tỉ lệ rule của picker nằm trong nhóm cao nhất, và phải > 50%.
    Mỗi rule chỉ thuộc 1 nhóm nên tối đa 1 nhóm vượt 50%. Trả (group | None, tỉ lệ)."""
    mine = _ids(info)
    if not mine:
        return None, 0.0
    best, share = None, 0.0
    for g in groups:
        sh = len(mine & _group_ids(g)) / len(mine)
        if sh > share:
            best, share = g, sh
    return (best, share) if share > min_share else (None, share)


def deviation(info, best, groups, cfg):
    """So rule thực tế của picker với config nhóm gần nhất -> (rule thừa, rule thiếu) dạng chữ hiển thị."""
    cat = {"Flow": {c["id"]: c["name"] for c in cfg["catalog"]["flow"]},
           "Dyn": {c["id"]: c["name"] for c in cfg["catalog"]["dyn"]}}
    extra_names = info.get("dyn_names") or {}

    def label(k, i):
        name = cat[k].get(i) or (extra_names.get(i) if k == "Dyn" else None)
        return f"{k}: {name}" if name else f"{k} #{i} (chưa có tên — bấm Sync rule)"
    owner = {}
    for g in groups:
        for t in _group_ids(g):
            owner[t] = g["name"]
    mine, want = _ids(info), _group_ids(best) if best else set()
    extra = sorted(mine - want)
    missing = sorted(want - mine)
    ex = [f"{label(k, i)} ({'thuộc ' + owner[(k, i)] if (k, i) in owner else 'chưa thuộc nhóm nào'})" for k, i in extra]
    ms = [label(k, i) for k, i in missing]
    return ex, ms


class Cache:
    """email -> Ops ID (lưu bền, theo kho) và Picker Skill (zone + group) của picker (RAM, có TTL)."""
    def __init__(self, ops=None):
        self.ops = ops if ops is not None else {}
        self.zones = {}


def run_refresh(session, whs, cfg, cache, progress, now=None, save_ops=None):
    now = now or datetime.now()
    warn = []
    snap = {"whs": whs, "ts": now.timestamp(), "raw": {}, "pickers": {}, "cot": {}, "multi": [], "deviations": [], "warnings": warn}
    factor = cfg["factor"] or 20
    groups = [g for g in cfg["groups"] if g["kind"] != "total"]
    if not any(g["flow_groups"] or g["dyn_groups"] for g in groups):
        warn.append("Chưa gán Flow/Dynamics group cho nhóm nào — vào tab Setting.")

    def safe(label, fn, default):
        try:
            return fn()
        except RateLimited:
            raise
        except WmsError as e:
            warn.append(f"{label}: {e}")
            return default

    # 1) Flow + Dynamics (mỗi group gọi 1 lần dù nằm ở nhóm nào)
    flow_ids = sorted({f for g in groups for f in g["flow_groups"]})
    dyn_ids = sorted({d for g in groups for d in g["dyn_groups"]})
    flow_by_id, tasks_by_id = {}, {}
    for i, fid in enumerate(flow_ids, 1):
        progress(f"Flow {i}/{len(flow_ids)}")
        flow_by_id[fid] = safe(f"Flow {fid}", lambda: api.flow_stats(session, fid), {})
    for i, did in enumerate(dyn_ids, 1):
        progress(f"Dynamics {i}/{len(dyn_ids)}")
        tasks_by_id[did] = safe(f"Dynamics {did}", lambda: api.dyn_tasks(session, did), [])

    group_tasks = {}
    for g in groups:
        flow, dyn, tasks = {}, {}, []
        for fid in g["flow_groups"]:
            for z, n in flow_by_id.get(fid, {}).items():
                flow[z] = flow.get(z, 0) + n
        for did in g["dyn_groups"]:
            for t in tasks_by_id.get(did, []):
                tasks.append(t)
                for z in t["zones"]:          # task nhiều zone: mỗi zone tính 1 task
                    dyn[z] = dyn.get(z, 0) + 1
        snap["raw"][g["id"]] = {"flow": flow, "dyn": dyn}
        group_tasks[g["id"]] = tasks

    # 2) Picker theo khung giờ tròn, 1/n zone — mỗi picker chỉ tính vào NHÓM mà Picker Skill của họ thuộc về
    #    (Flow Pick group hoặc Dynamic Wave group trùng với group đã tick ở Setting)
    progress("Picker...")
    email = cfg.get("user_email") or session.user_email
    people = safe("Picker", lambda: _collect_pickers(session, now, email, cache, cfg, progress, save_ops), [])
    pickers = {"total": {}}
    for g in groups:
        pickers[g["id"]] = {}
    multi, devs, unknown = [], [], set()
    known = {"Flow": {c["id"] for c in cfg["catalog"]["flow"]}, "Dyn": {c["id"] for c in cfg["catalog"]["dyn"]}}
    for em, name, info in people:
        zones = info["zones"]
        unknown |= {(k, i) for k, i in _ids(info) if i not in known[k] and not (info.get("dyn_names") or {}).get(i)}
        best, share = classify(info, groups)
        # Chỉ báo rule THỪA so với nhóm gần nhất. Rule thiếu (picker chưa đủ rule của nhóm / chưa có rule nào) bỏ qua hoàn toàn.
        ex, _ms = deviation(info, best, groups, cfg)
        if best is None:
            if ex:
                devs.append({"email": em, "name": name, "group": "", "share": share, "extra": ex})
            continue
        if ex:
            devs.append({"email": em, "name": name, "group": best["name"], "share": share, "extra": ex})
        if not zones:
            continue
        n = len(zones)
        if n > 1:
            multi.append({"email": em, "name": name, "zones": zones, "groups": [best["name"]]})
        for key in ("total", best["id"]):
            for z in zones:
                e = pickers[key].setdefault(z, {"p": 0.0, "list": []})
                e["p"] += 1.0 / n
                e["list"].append({"email": em, "name": name, "n": n, "groups": [best["name"]]})
    snap["pickers"], snap["multi"], snap["deviations"] = pickers, multi, devs
    snap["unknown_rules"] = sorted(f"{k} {i}" for k, i in unknown)       # rule picker đang có nhưng chưa có tên trong danh sách Sync
    unk = sum(1 for d in devs if not d["group"])
    if unk:
        warn.append(f"{unk} picker không có nhóm nào chiếm >50% rule nên không được tính — xem nút \"Picker thừa rule\".")

    # 3) COT đang báo của từng nhóm + pending (COT backlog) + top zone
    active = {g["id"]: r for g in groups if (r := cotmod.find_active(g["cots"], now))}
    backlog = {}
    for d in sorted({r[0].date() for r in active.values()}):
        progress(f"COT backlog {d}")
        rows = safe(f"COT backlog {d}", lambda: api.cot_backlog(session, d.isoformat()), [])
        backlog[d] = {str(r.get("cut_off_time"))[:5]: r for r in rows}
    for g in groups:
        if g["id"] not in active:
            continue
        cdt, c, stop = active[g["id"]]
        row = backlog.get(cdt.date(), {}).get(cdt.strftime("%H:%M"))
        info = {"time": c["time"], "dt": cdt.isoformat(), "next_day": cdt.date() > now.date(), "late": cotmod.is_late(cdt, stop, now),
                "pending": int(row.get("created_count") or 0) + int(row.get("pending_pick_count") or 0) if row else 0,   # created + pending pick
                "completion": row.get("completion") if row else None, "top": []}
        cflow = {}
        if g["flow_groups"]:
            zs = [z for z, n in snap["raw"][g["id"]]["flow"].items() if n > 0]
            for i, z in enumerate(zs, 1):
                progress(f"Flow COT {c['time']} {g['name']} {i}/{len(zs)}")
                n = safe(f"Flow COT {z}", lambda: api.flow_cot_zone_total(session, cdt, z, g["flow_groups"]), 0)
                if n:
                    cflow[z] = n
        cdyn, target = {}, cdt.timestamp()
        for t in group_tasks[g["id"]]:
            if abs(t["cot"] - target) <= 60:
                for z in t["zones"]:
                    cdyn[z] = cdyn.get(z, 0) + 1
        rank = sorted(set(cflow) | set(cdyn), key=lambda z: -(cflow.get(z, 0) / factor + cdyn.get(z, 0)))
        info["top"] = [{"zone": z, "flow": cflow.get(z, 0), "dyn": cdyn.get(z, 0)} for z in rank[:5]]
        snap["cot"][g["id"]] = info
    return snap


def _collect_pickers(session, now, email, cache, cfg, progress, save_ops):
    hour_from = int(now.timestamp() // 3600 * 3600)
    staff = api.productivity(session, hour_from, email)
    ttl = (cfg.get("picker_ttl_min") or 0) * 60
    out = []
    for i, (em, name) in enumerate(staff, 1):
        uid = cache.ops.get(em)
        if uid is None:
            progress(f"Ops ID {i}/{len(staff)}")
            uid = api.ops_id(session, em)
            if uid is None:
                continue
            cache.ops[em] = uid
            if save_ops:
                save_ops(cache.ops)
        hit = cache.zones.get(em)
        if hit and ttl and time.time() - hit[0] < ttl:
            info = hit[1]
        else:
            progress(f"Picker skill {i}/{len(staff)}")
            info = api.picker_skill(session, uid)
            cache.zones[em] = (time.time(), info)
        out.append((em, name, info))
    return out
