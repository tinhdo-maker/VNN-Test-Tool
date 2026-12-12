"""Auto Swap Picker: chạy trên 1 máy duy nhất do người dùng tự bật (không dùng Apps Script/Sheet).
Cài đặt (ca làm, không swap, nhóm ưu tiên...) và log lưu cục bộ theo kho; chỉ máy nào bật công tắc mới ghi lên WMS."""
import csv
import socket
import time
from datetime import date, datetime, timedelta

from . import api, assign, settings
from .calc import compute_zones
from .fetcher import Cache, run_refresh
from .session import RateLimited

DEFAULT_INTERVAL_MIN = 7.5
LEGACY_DEFAULT_SHIFTS = "07:00,13:00,22:00"
DEFAULT_SHIFTS = "06:00,18:00"
DOUBLE_EDGE_SHIFTS = "06:00,18:00"
MIN_INTERVAL_MIN = 0.5
MAX_INTERVAL_MIN = 60
CYCLE_SEC = round(DEFAULT_INTERVAL_MIN * 60)  # tương thích với các lời gọi cũ
BLACKOUT_SEC = CYCLE_SEC  # cửa sổ chờ đầu giờ/đầu ca giữ nguyên 7.5 phút
COOL_SEC = 30 * 60       # picker vừa bị chuyển thì 30 phút sau mới được chuyển tiếp
LOG_DIR = settings.APP_DIR / "autoswap_logs"
LOG_HEAD = ["Ngày giờ", "Picker", "Loại đơn", "Từ zone", "Sang zone", "Kết quả", "Máy"]


# ---------- cài đặt cục bộ (theo kho) ----------
def load_conf(whs):
    conf = {"max": 3, "interval_min": DEFAULT_INTERVAL_MIN,
            "normal_shifts": DEFAULT_SHIFTS, "double_edge_shifts": DOUBLE_EDGE_SHIFTS,
            "two_shift_days": {}, "no_pickers": [], "no_zones": [], "groups": []}
    saved = settings.load_json(whs, "autoswap_conf", {})
    conf.update({k: v for k, v in saved.items() if k in conf})
    # Nâng lịch mặc định cũ (3 ca) lên lịch 2 ca 06:00/18:00 theo yêu cầu mới.
    if saved.get("normal_shifts") == LEGACY_DEFAULT_SHIFTS:
        conf["normal_shifts"] = DEFAULT_SHIFTS
    if not isinstance(conf.get("two_shift_days"), dict):
        conf["two_shift_days"] = {}
    try:
        conf["interval_min"] = min(MAX_INTERVAL_MIN, max(MIN_INTERVAL_MIN, float(conf["interval_min"])))
    except (TypeError, ValueError):
        conf["interval_min"] = DEFAULT_INTERVAL_MIN
    # Alias chỉ để tương thích với các tích hợp cũ; lịch mới không đọc theo thứ.
    conf["shifts"] = [conf["normal_shifts"]] * 7
    return conf


def save_conf(whs, conf):
    settings.save_json(whs, "autoswap_conf", {k: v for k, v in conf.items() if k != "shifts"})


# ---------- log cục bộ: CSV theo ngày + kho (mở bằng Excel được) ----------
def log_path(whs, day=None):
    return LOG_DIR / f"{whs}_{(day or datetime.now()):%Y-%m-%d}.csv"


def append_log(whs, picker, group, src, dst, result, machine, now=None):
    now = now or datetime.now()
    path = log_path(whs, now)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(LOG_HEAD)
        w.writerow([f"{now:%Y-%m-%d %H:%M:%S}", picker, group, src, dst, result, machine])


def append_cycle_log(whs, result, machine, now=None):
    """Ghi một lần tính toán/đọc lỗi vào cùng log CSV với các lần chuyển picker."""
    append_log(whs, "", "", "", "", result, machine, now)


def machine_name(cfg, session):
    email = cfg.get("user_email") or session.user_email
    return f"{email}|{socket.gethostname()}"


def read_all_log(whs, day=None):
    try:
        with open(log_path(whs, day), newline="", encoding="utf-8-sig") as f:
            return list(csv.reader(f))[1:]
    except OSError:
        return []


def read_log(whs, day=None):
    """Các lượt xử lý thật; loại dòng tóm tắt và gợi ý để summary không đếm chúng."""
    return [r for r in read_all_log(whs, day)
            if len(r) >= 6 and r[1] and not str(r[5]).startswith("Gợi ý")]


def summary(whs, day=None):
    """(số picker, số lượt) đã chuyển thành công trong ngày."""
    ok = [r for r in read_log(whs, day) if len(r) >= 6 and r[5] == "OK"]
    return len({r[1] for r in ok}), len(ok)


def default_two_shift_days(year, selected_month):
    """Các ngày trong tháng thuộc cụm ngày đôi -1 đến +3, tính từ ngày/tháng trùng nhau."""
    days = set()
    for target_year in (year - 1, year, year + 1):
        for candidate_month in range(1, 13):
            try:
                double_day = date(target_year, candidate_month, candidate_month)
            except ValueError:
                continue
            for offset in range(-1, 4):
                day = double_day + timedelta(days=offset)
                if day.year == year and day.month == selected_month:
                    days.add(day.isoformat())
    return days


def shifts_for_date(day, conf):
    """Ngày được đánh dấu 2 ca dùng lịch đặc biệt; ngày còn lại dùng lịch thường."""
    if isinstance(day, datetime):
        day = day.date()
    month_key = day.strftime("%Y-%m")
    monthly = conf.get("two_shift_days", {})
    selected = monthly.get(month_key) if month_key in monthly else default_two_shift_days(day.year, day.month)
    is_two_shift_day = day.isoformat() in selected
    return conf.get("double_edge_shifts", DOUBLE_EDGE_SHIFTS) if is_two_shift_day else conf.get("normal_shifts", DEFAULT_SHIFTS)


def interval_seconds(conf):
    try:
        minutes = float(conf.get("interval_min", DEFAULT_INTERVAL_MIN))
    except (TypeError, ValueError):
        minutes = DEFAULT_INTERVAL_MIN
    minutes = min(MAX_INTERVAL_MIN, max(MIN_INTERVAL_MIN, minutes))
    return round(minutes * 60)


def in_blackout(now, shifts, interval_sec=None):
    """Bỏ qua 7.5 phút đầu mỗi giờ và đầu ca để dữ liệu picker kịp cập nhật."""
    interval_sec = CYCLE_SEC if interval_sec is None else interval_sec
    if now.minute * 60 + now.second < interval_sec:
        return True
    for t in filter(None, (x.strip() for x in shifts.split(","))):
        h, m = map(int, t.split(":"))
        start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if timedelta(0) <= now - start < timedelta(seconds=interval_sec):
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
    # Với picker ngoài WHS base, Assign Pro hỏi Wave Type rồi mới gán Flow Pick.
    # Auto Swap không thể mở hộp thoại từ worker thread, nên giữ loại đang có;
    # nếu WMS không trả loại hiện tại thì dùng mặc định 4 loại như hộp thoại Assign Pro.
    wave_types = cur.get("wave_types") or [value for _name, value in assign.WAVE_TYPES]
    ask = lambda kind, _prefill: wave_types if kind == "wave_types" else None
    ctx = assign.Ctx(lambda lvl, text: errors.append(text) if lvl == "err" else None, ask)
    assign.run_assign(session, req, ctx)
    if api.picker_skill(session, uid)["zones"] == [m["dst"]] and not errors:
        return "OK"
    return "Lỗi: " + ("; ".join(errors)[:200] or "WMS chưa đổi zone")


def run_cycle(session, whs, cfg, opt, ops, prev_red, progress, conf, state):
    """1 nhịp (gọi mỗi phút). state = {'last_run': ts, 'recent': {email: ts}} giữ trong RAM của máy này."""
    machine = machine_name(cfg, session)
    res = {"red": prev_red, "lines": [], "tracking": [], "whs": whs}
    now = datetime.now()
    if state.get("halted"):
        return dict(res, status="Auto Swap đã dừng sau khi WMS trả HTTP 403/429")
    cycle_sec = interval_seconds(conf)
    shifts = shifts_for_date(now, conf)
    wait = cycle_sec - (time.time() - state.get("last_run", 0))
    if in_blackout(now, shifts, BLACKOUT_SEC) or wait > 0:
        return dict(res, status="Máy này đang chạy Auto Swap, chờ lượt cân kế tiếp")
    cache = Cache(ops)
    try:
        snap = run_refresh(session, whs, cfg, cache, progress)
    except RateLimited as e:
        state["last_run"] = time.time()
        now = datetime.now()
        report = f"{now:%Y-%m-%d %H:%M} — WMS trả HTTP 403/429; đã dừng Auto Swap, không gọi lại: {e}"
        append_cycle_log(whs, report, machine, now)
        res["tracking"].append(report)
        res["halted"] = state["halted"] = True
        return dict(res, status="Auto Swap đã dừng sau HTTP 403/429")
    except Exception:
        state["last_run"] = time.time()
        raise
    if any(w.startswith(("Flow ", "Dynamics ", "Picker")) and ":" in w for w in snap["warnings"]):
        state["last_run"] = time.time()
        now = datetime.now()
        details = " · ".join(snap["warnings"])
        report = f"{now:%Y-%m-%d %H:%M} — dữ liệu lấy thiếu, bỏ qua lượt tính: {details}"
        append_cycle_log(whs, report, machine, now)
        res["tracking"].append(report)
        return dict(res, status="Dữ liệu lấy thiếu, bỏ qua lượt này")
    state["last_run"] = time.time()
    state["recent"] = {k: v for k, v in state.get("recent", {}).items() if time.time() - v < COOL_SEC}
    moves, res["red"] = plan(snap, cfg, conf, list(state["recent"]), prev_red)
    calculated_at = datetime.now()
    if not moves:
        report = f"{calculated_at:%Y-%m-%d %H:%M} — không có picker cần chuyển"
    elif opt["dry"]:
        report = f"{calculated_at:%Y-%m-%d %H:%M} — có {len(moves)} picker được đề xuất; không ghi lên WMS"
    else:
        report = f"{calculated_at:%Y-%m-%d %H:%M} — có {len(moves)} picker cần chuyển"
    append_cycle_log(whs, report, machine, calculated_at)
    res["tracking"].append(report)
    succeeded = skipped = failed = 0
    for index, m in enumerate(moves):
        text = f"{calculated_at:%H:%M} {m['picker']} [{m['group']['name']}] {m['src']} → {m['dst']}"
        if opt["dry"]:
            res["lines"].append("Gợi ý: " + text)
            append_log(whs, m["picker"], m["group"]["name"], m["src"], m["dst"],
                       "Gợi ý (chỉ gợi ý, không ghi lên WMS)", machine, calculated_at)
            continue
        changed_whs = session.whs != whs
        if changed_whs:
            result = "Bỏ qua: đã đổi kho"
        else:
            try:
                result = do_move(session, whs, cfg, cache, m)
            except RateLimited as e:
                result = f"Lỗi: HTTP 403/429 — đã dừng, không gọi lại ({e})"
            except Exception as e:  # noqa: BLE001
                result = f"Lỗi: {e}"
        if not changed_whs:
            res["lines"].append(f"{text}: {result}")
        append_log(whs, m["picker"], m["group"]["name"], m["src"], m["dst"], result, machine)
        if result == "OK":
            succeeded += 1
        elif result.startswith("Bỏ qua"):
            skipped += 1
        else:
            failed += 1
        if not result.startswith("Bỏ qua"):
            state["recent"][m["picker"]] = time.time()
        if "HTTP 403/429" in result:
            halted_at = datetime.now()
            res["halted"] = state["halted"] = True
            for pending in moves[index + 1:]:
                skipped_result = "Bỏ qua: Auto Swap đã dừng sau HTTP 403/429"
                append_log(whs, pending["picker"], pending["group"]["name"], pending["src"],
                           pending["dst"], skipped_result, machine, halted_at)
                res["lines"].append(
                    f"{halted_at:%H:%M} {pending['picker']} [{pending['group']['name']}] "
                    f"{pending['src']} → {pending['dst']}: {skipped_result}"
                )
                skipped += 1
            break
    mode = "chỉ gợi ý" if opt["dry"] else "ghi lên WMS"
    if not moves:
        status = f"Máy này đang chạy Auto Swap ({mode}) — {report}"
    elif opt["dry"]:
        status = f"Máy này đang chạy Auto Swap ({mode}), có {len(moves)} gợi ý"
    elif res.get("halted"):
        status = (f"Auto Swap đã dừng sau HTTP 403/429 — "
                  f"{succeeded} thành công · {skipped} bỏ qua · {failed} lỗi")
    else:
        status = (f"Máy này đang chạy Auto Swap ({mode}) — kết quả: "
                  f"{succeeded} thành công · {skipped} bỏ qua · {failed} lỗi")
    return dict(res, status=status)
