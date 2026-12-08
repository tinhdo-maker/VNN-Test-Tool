"""Export / Import cài đặt để đồng bộ giữa nhiều máy (file .json). Không chứa thông tin cá nhân của từng máy."""
import copy
import re
from datetime import datetime

FORMAT = "omp-settings"
FORMAT_VER = 1
# Giữ nguyên theo từng máy (không ghi đè khi import): email đăng nhập/operator + giao diện light/dark
LOCAL_KEYS = ("user_email", "operator_email", "theme", "theme_color")
TIME_RE = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")


def export_payload(cfg, whs, app_version):
    data = {k: copy.deepcopy(v) for k, v in cfg.items() if k not in LOCAL_KEYS}
    return {"format": FORMAT, "format_version": FORMAT_VER, "app_version": app_version, "whs": whs,
            "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "settings": data}


def parse_import(payload, current_cfg):
    """-> (cfg_mới, whs_trong_file). Ném ValueError (thông báo tiếng Việt) nếu file không hợp lệ."""
    if not isinstance(payload, dict) or payload.get("format") != FORMAT or not isinstance(payload.get("settings"), dict):
        raise ValueError("Đây không phải file cài đặt xuất từ Outbound Master Picking.")
    if int(payload.get("format_version") or 0) > FORMAT_VER:
        raise ValueError("File được xuất từ bản app mới hơn — hãy cập nhật app rồi import lại.")
    st = payload["settings"]
    groups = st.get("groups")
    if not isinstance(groups, list) or not groups:
        raise ValueError("File thiếu danh sách nhóm.")
    ids = set()
    for i, g in enumerate(groups, 1):
        if not isinstance(g, dict) or not g.get("id") or not g.get("name"):
            raise ValueError(f"Nhóm thứ {i} thiếu id/tên.")
        if g["id"] in ids:
            raise ValueError(f"Trùng id nhóm: {g['id']}")
        ids.add(g["id"])
        for k in ("flow_groups", "dyn_groups", "channels"):
            if not isinstance(g.get(k, []), list):
                raise ValueError(f"Nhóm {g['name']}: '{k}' phải là danh sách.")
        for c in g.get("cots", []):
            if not (isinstance(c, dict) and TIME_RE.match(str(c.get("time", ""))) and TIME_RE.match(str(c.get("stop", "")))):
                raise ValueError(f"Nhóm {g['name']}: COT sai định dạng giờ.")
        g.setdefault("kind", "normal"); g.setdefault("color", "#16A085")
        g.setdefault("thr_flow", 20); g.setdefault("thr_dyn", 1)
        for k in ("flow_groups", "dyn_groups", "cots", "channels"):
            g.setdefault(k, [])
    if not any(g["kind"] == "total" for g in groups):
        raise ValueError("File thiếu nhóm Total.")
    if st.get("mode") not in (None, "OR", "AND"):
        raise ValueError("Điều kiện xanh phải là OR hoặc AND.")
    if st.get("cot_stop_v") != 2:      # file xuất từ bản cũ: giờ ngừng báo kiểu cũ -> đổi sang kiểu mới
        from .settings import migrate_cot_stops
        migrate_cot_stops(groups)
        st["cot_stop_v"] = 2
    new = copy.deepcopy(current_cfg)
    for k, v in st.items():
        if k not in LOCAL_KEYS and k in new:
            new[k] = v
    for k, v in current_cfg["catalog"].items():
        new["catalog"].setdefault(k, v)
    return new, payload.get("whs")
