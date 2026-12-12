"""Các API WMS dùng cho Picker Manager (CHỈ ĐỌC)."""
from datetime import datetime

APPS = "/api/v2/apps"
MGMT = "/mgmt/api/wms_pc/forward_wms_be/api/v2/openapi/mgmt"
PAGE = 20


# ---- Sync danh sách tên group (cho Setting) ----
def list_flow_groups(s):
    d = s.request("GET", f"{APPS}/process/outbound/flowpicking/select_flow_pick_group_id")
    return [{"id": str(x["group_rule_id"]), "name": x.get("group_rule_name") or str(x["group_rule_id"])}
            for x in d.get("setting_list", [])]


def list_dyn_groups(s, whs, count=200, max_pages=10):
    """Danh sách Dynamic Wave group (id + tên). Lấy theo trang để không sót group khi danh sách dài;
    nếu WMS bỏ qua phân trang (trả lại cùng danh sách) thì dừng ngay khi không có group mới."""
    out, seen = [], set()
    for page in range(1, max_pages + 1):
        d = s.request("GET", f"{APPS}/config/waverule/search_dynamic_wave_rule_group_list?whs_id={whs}"
                             f"&pageno={page}&count={count}")
        rows = d.get("list") or []
        new = [x for x in rows if str(x["id"]) not in seen]
        for x in new:
            seen.add(str(x["id"]))
            out.append({"id": str(x["id"]), "name": x.get("group_name") or str(x["id"])})
        if not new or len(rows) < count:
            break
    return out


# ---- Flow: đơn theo zone của 1 Flow Pick group ----
def flow_stats(s, gid):
    d = s.request("GET", f"{APPS}/process/flowpicking/get_progress_monitoring_stats"
                         f"?group_id={gid}&area_dimension_type=1&efficiency_ratio=1")
    return {a["area_name"]: int(a.get("order_qty") or 0)
            for a in d.get("area_stat_list", []) if not a.get("is_total") and a.get("area_name")}


# ---- Dynamics: task chưa gán (task_status 0) của 1 Dynamic Wave Order Group ----
def dyn_tasks(s, gid):
    tasks, page = [], 1
    while page <= 50:
        d = s.request("POST", f"{APPS}/process/taskcenter/virtual_pickingtask/search_sales_sub_picking_task",
                      {"dynamic_wave_order_group_id_list": [int(gid)], "fulfillment_chain_dest_zone_list": [],
                       "pageno": page, "count": PAGE})
        rows = d.get("list") or []
        tasks += rows
        if not rows or len(tasks) >= int(d.get("total") or 0):
            break
        page += 1
    out = []
    for t in tasks:
        if t.get("task_status") != 0:
            continue
        zones = [z.strip() for z in str(t.get("zone_list") or "").split(",") if z.strip()]
        out.append({"zones": zones, "cot": int(t.get("cut_off_time") or 0)})
    return out


# ---- COT backlog: created_count = đơn COT đó chưa pick ----
def cot_backlog(s, date_str):
    d = s.request("POST", f"{MGMT}/cot_backlog_order/data_wms__warehouse_operation_whs__outbound_backlog_order__ri",
                  {"data_type": 1, "time_type": 2, "date": date_str})
    return d.get("list") or []


# ---- Flow đơn chưa pick của 1 COT + 1 zone (field total) ----
def flow_cot_zone_total(s, cot_dt, zone, flow_group_ids):
    ts = int(cot_dt.timestamp())
    midnight = int(datetime.combine(cot_dt.date(), datetime.min.time()).timestamp())
    body = {"region": [], "pcot_range_type": [], "shop_id_list": [], "shop_filter_type": 1, "channel_id_list": [],
            "category_id_list": [], "category_filter_type": 1, "sku_id_list": [], "sku_filter_type": 1,
            "order_no_list": [], "order_filter_type": 1, "start_cut_off_time": ts - 60, "end_cut_off_time": ts + 60,
            "cut_off_time_period_list": [], "urgent_flag_list": [], "order_structure_list": [],
            "fulfillment_chain_id_list": [], "flow_pick_mode_list": [], "sku_size_list": [],
            "flow_pick_group_id_list": list(flow_group_ids), "swop_flag_list": [], "pre_allocate_park_list": [],
            "production_cut_off_time": midnight,   # giả định: 00:00 ngày COT (theo mẫu), cần kiểm chứng
            "assigner_list": [], "zone_id_list": [zone], "order_status_list": [], "order_size_list": [],
            "consumable_id_filter_type": 1, "consumable_id_list": [], "outer_consumable_filter_type": 1,
            "outer_consumable_subject_list": [], "outer_consumable_subject_type": 0, "pre_allocate_loc_list": [],
            "pageno": 1, "count": PAGE}
    d = s.request("POST", f"{APPS}/process/outbound/salesorder/search_created_flow_pick_order_detail", body)
    return int(d.get("total") or 0)


# ---- Picker ----
def productivity(s, hour_from, email):
    """Picker có hoạt động trong khung giờ tròn [hour_from, hour_from+3599]. Trả [(email, name)]."""
    res, page = [], 1
    while page <= 30:
        d = s.request("POST", f"{MGMT}/workspace/pc/data_wms__warehouse_operation_whs__outbound_productivity_info_ri",
                      {"from_time": hour_from, "to_time": hour_from + 3599, "task_type": 40, "dim_type": "individual",
                       "query_column": "item_count", "order_by_column_key": "", "order_type": "desc",
                       "staff_email": "", "time_interval": 3600, "pageno": page, "count": PAGE, "user_email": email})
        rows = d.get("list") or []
        res += [(r["staff_email"], r.get("local_staff_name") or r.get("staff_name") or r["staff_email"])
                for r in rows if r.get("staff_email")]
        if not rows or len(res) >= int(d.get("total") or 0):
            break
        page += 1
    return res


def ops_id(s, email):
    from urllib.parse import quote
    d = s.request("GET", f"{APPS}/labor/staffrecord/search_staff_activity?staff_email={quote(email)}&pageno=1&count=20")
    ids = {r["wms_user_id"] for r in d.get("list", []) if r.get("wms_user_id")}
    return ids.pop() if len(ids) == 1 else None


def picker_skill(s, uid):
    """Picker Skill của 1 picker: zone, Flow/Dynamic groups và Wave Type hiện tại."""
    d = s.request("POST", f"{APPS}/process/outbound/pickerskill/search_picker_skill",
                  {"user_id_email": str(uid), "pageno": 1, "count": PAGE})
    rows = d.get("list") or []
    row = next((r for r in rows if str(r.get("user_id")) == str(uid)), rows[0] if rows else None)
    if not row:
        return {"zones": [], "flow": [], "dyn": []}
    zones = [z for c in row.get("working_zone_detail_list") or [] for z in c.get("zone_list") or []]
    if not zones:
        zones = [z.strip() for z in str(row.get("zones") or "").split(",") if z.strip()]
    flow = [str(x) for x in row.get("setting_group_id_list") or [] if x not in (None, "", 0)]
    wave_types = []
    for value in row.get("flow_pick_mode_list") or []:
        try:
            wave_types.append(int(value))
        except (TypeError, ValueError):
            continue
    dyn_rows = row.get("dynamic_wave_group_list") or row.get("dynamic_wave_order_group_list") or []
    dyn = [str(g.get("group_id")) for g in dyn_rows if isinstance(g, dict) and g.get("group_id")]
    # nếu WMS có trả kèm tên group trong Picker Skill thì giữ lại để hiện tên cho group không có trong danh sách Sync
    names = {str(g.get("group_id")): str(n) for g in dyn_rows if isinstance(g, dict) and g.get("group_id")
             for n in [g.get("group_name") or g.get("dynamic_wave_group_name") or g.get("name")] if n}
    return {"zones": sorted(set(zones)), "flow": sorted(set(flow)), "dyn": sorted(set(dyn)),
            "dyn_names": names, "wave_types": sorted(set(wave_types))}


def picker_zones(s, uid):
    return picker_skill(s, uid)["zones"]
