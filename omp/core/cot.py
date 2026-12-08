from datetime import datetime, timedelta, time


def parse_hms(s):
    p = [int(x) for x in str(s).strip().split(":")]
    return time(p[0], p[1], p[2] if len(p) > 2 else 0)


def _lead(cot_t, stop_t):
    """Giờ ngừng báo luôn nằm TRƯỚC giờ COT (cùng chu kỳ 24h): khoảng cách = (giờ COT - giờ ngừng) mod 24h."""
    s = lambda t: t.hour * 3600 + t.minute * 60 + t.second
    return timedelta(seconds=(s(cot_t) - s(stop_t)) % 86400)


def find_active(cots, now):
    """COT đang báo của 1 nhóm. Mỗi COT lặp lại hằng ngày; mỗi lần COT có 1 giờ ngừng báo nằm trước nó
    (vd COT 23:59 ngừng báo 22:35: trước 22:35 báo COT 23:59 hôm nay, từ 22:35 báo COT 23:59 ngày mai).
    Lấy COT sớm nhất (theo giờ COT) mà giờ ngừng báo của nó chưa tới. Trả (cot_dt, cot_dict, stop_dt) hoặc None."""
    cands = []
    for c in cots:
        t = parse_hms(c["time"])
        lead = _lead(t, parse_hms(c["stop"]))
        for d in (-1, 0, 1, 2):
            cot_dt = datetime.combine((now + timedelta(days=d)).date(), t)
            stop_dt = cot_dt - lead
            if stop_dt > now:
                cands.append((cot_dt, c, stop_dt))
    if not cands:
        return None
    cands.sort(key=lambda x: x[0])
    return cands[0]


def is_late(cot_dt, stop_dt, now, lead_min=5):
    """Nhãn "trễ": chỉ hiện trong `lead_min` phút cuối trước giờ ngừng báo của COT đang báo.
    Hết giờ ngừng báo thì find_active đã chuyển sang COT kế tiếp nên nhãn tự biến mất."""
    return stop_dt - timedelta(minutes=lead_min) <= now < stop_dt
