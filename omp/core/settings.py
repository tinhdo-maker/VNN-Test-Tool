"""Cài đặt lưu theo máy + theo kho (whs_id): %APPDATA%/OutboundMasterPicking/settings_<whs>.json"""
import copy
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

APP_DIR = Path(os.environ.get("APPDATA") or (Path.home() / ".config")) / "OutboundMasterPickingTest"


COT_STOP_VER = 2   # 2 = giờ ngừng báo nằm TRƯỚC giờ COT (bản cũ: ngừng sau COT 30')

# Giờ ngừng báo mặc định (sửa được trong Setting). Khóa: (id nhóm, giờ COT)
DEFAULT_STOPS = {
    ("sdd", "10:15"): "09:20", ("sdd", "14:45"): "14:20",
    ("intra", "03:00"): "00:35", ("intra", "06:00"): "03:35", ("intra", "20:00"): "17:35", ("intra", "23:50"): "21:35",
    ("normal", "23:59:59"): "22:35",
}


def _minus(t, minutes):
    p = [int(x) for x in t.split(":")]
    dt = datetime(2000, 1, 1, p[0], p[1], p[2] if len(p) > 2 else 0) - timedelta(minutes=minutes)
    return dt.strftime("%H:%M")


def _cots(gid, *ts):
    return [{"time": t, "stop": DEFAULT_STOPS.get((gid, t)) or _minus(t, 25)} for t in ts]


def migrate_cot_stops(groups):
    """Cấu hình cũ (giờ ngừng báo sau COT) -> kiểu mới (trước COT). COT mặc định lấy giờ mặc định mới;
    COT tự thêm được đặt ngừng báo trước COT 25 phút — vào Setting chỉnh lại nếu cần."""
    for g in groups:
        for c in g.get("cots", []):
            c["stop"] = DEFAULT_STOPS.get((g.get("id"), c["time"])) or _minus(c["time"], 25)


def _group(gid, name, color, cots, kind="normal", channels=None):
    return {"id": gid, "kind": kind, "name": name, "color": color,
            "thr_flow": 20, "thr_dyn": 1, "flow_groups": [], "dyn_groups": [], "cots": cots,
            "channels": channels or []}   # channels = Preferred 3PL (channel_id) khi Assign


def default_config():
    return {
        "factor": 20,          # Flow / factor + Dynamics
        "mode": "OR",          # xanh khi đạt 1 trong 2 ngưỡng (OR) hoặc cả hai (AND)
        "refresh_min": 5,
        "theme": "light",
        "theme_color": "",     # màu chủ đạo người dùng chọn (#RRGGBB); trống = xanh biển mặc định (theo từng máy)
        "user_email": "",
        "picker_ttl_min": 5,   # 0 = tra lại skill mọi lần refresh
        "cot_stop_v": COT_STOP_VER,
        "groups": [
            _group("total", "Total", "#1C2C5B", [], kind="total"),
            _group("sdd", "SDD", "#F59E0B", _cots("sdd", "10:15", "14:45"), channels=["50051"]),
            _group("intra", "Intra", "#8B5CF6", _cots("intra", "03:00", "06:00", "20:00", "23:50"), channels=["50021", "50057"]),
            _group("normal", "Normal", "#2E86DE", _cots("normal", "23:59:59"),
               channels=["50011", "50021", "50025", "50032", "50039", "50052", "50053", "50057"]),
        ],
        "picker_skill_rule_id": "Pick0452",   # Assign: Picking Rule ID cho Picker Skill
        "operator_email": "",                # Assign: hỏi qua hộp thoại lúc cần, rồi nhớ
        "cot_windows": {},     # khung giờ COT (tab ⚡ COT) người dùng đã sửa; trống = mặc định
        "catalog": {"flow": [], "dyn": [], "zones": [], "clusters": {}},   # lấy từ Sync
    }


def _path(whs, name="settings"):
    return APP_DIR / f"{name}_{whs or '_default'}.json"


def load_json(whs, name, default):
    try:
        return json.loads(_path(whs, name).read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(whs, name, data):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    _path(whs, name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load(whs):
    cfg = default_config()
    saved = load_json(whs, "settings", {})
    cfg.update(saved)
    if saved and saved.get("cot_stop_v") != COT_STOP_VER:      # file cài đặt từ bản cũ
        migrate_cot_stops(cfg["groups"])
        cfg["cot_stop_v"] = COT_STOP_VER
    for k, v in default_config()["catalog"].items():
        cfg["catalog"].setdefault(k, v)
    for g in cfg["groups"]:
        g.setdefault("channels", [])
    return cfg


def save(whs, cfg):
    save_json(whs, "settings", cfg)


def structure_signature(cfg):
    """Phần cấu hình ảnh hưởng tới việc lấy dữ liệu (đổi thì phải refresh)."""
    return json.dumps([[g["id"], g["flow_groups"], g["dyn_groups"], g["cots"]] for g in cfg["groups"]],
                      sort_keys=True) + str(cfg["factor"])
