"""Panel Assign — PHẦN DUY NHẤT GHI LÊN WMS. Port từ Assign Picker Pro v2.3.2 (SPEC).
Không có Type Setting. 'Wave' = nhóm trong Setting (Flow group + Dynamic group + Preferred 3PL)."""
import re
import time

from .api import APPS, PAGE

BIT_AREA, BIT_3PL, BIT_FPZ, BIT_FPG, BIT_DW = 1, 4, 8, 16, 32
WAVE_TYPES = [("MSAQ", 8), ("MSSQ", 2), ("SSAQ", 4), ("SSSQ", 1)]   # flow_pick_mode_list

CHANNEL_NAMES = {   # dữ liệu kho VNN 10/2026 — kho khác tự cấu hình trong Setting
    "50011": "Giao Hàng Nhanh", "50021": "SPX Express", "50025": "SPX - Hàng Cồng Kềnh",
    "50032": "GHN - Hàng Cồng Kềnh", "50033": "Ahamove SBS - Trong Ngày", "50039": "Tủ nhận hàng - Viettel Smartbox",
    "50044": "Ahamove - Trong Ngày", "50051": "SPX Express SBS - Trong Ngày", "50052": "Tủ nhận hàng - SPX",
    "50053": "Điểm nhận hàng", "50057": "SPX Express NDD - Trong Ngày"}

PICKER_SKILL_TEMPLATE = {
    "rule_name": "ALL ZOne Picking dispatch", "high_value": 0, "high_value_hardrestrict": 1,
    "high_value_hardrestrict_applyurgent": 0, "bulky": 0, "bulky_hardrestrict": 0, "bulky_hardrestrict_applyurgent": 0,
    "zone_clusters": "", "zone_clusters_hardrestrict": 1, "zone_clusters_hardrestrict_applyurgent": 1,
    "lane_codes": "", "lane_codes_hardrestrict": 0, "lane_codes_hardrestrict_applyurgent": 0, "pick_method": 1,
    "allow_pda_sorting": 0, "bulky_task_only": 0, "preferred_lane_code_only": 0, "is_default": 1, "system": 0,
    "multi_picker": 0, "shop_id_list": [], "shop_hardrestrict": 0, "shop_hardrestrict_applyurgent": 0, "multi_tote": 1,
    "allow_pda_click_next_prev": 1,
    "wave_types": "Single SKU Single QTY,Mix SKU Any QTY,Single SKU Any QTY,Mix SKU Single QTY",
    "wave_type_hardrestrict": 1, "wave_type_hardrestrict_applyurgent": 0, "highlight_location_rule": "3",
    "max_number_of_totes": 9, "auto_push_task": 0, "rollback_assigned_scan_out": 1, "rollback_assigned_time": 120,
    "picking_mode": 0, "pick_qty_threshold": 6, "allow_copy_input": 0, "allow_inventory_display": 0, "max_task_qty": 3,
    "display_pending_task": 0, "sku_info_display": None, "task_info_display": None, "complete_info_display": None,
    "fulfillment_chain_id_list": [], "ffc_id_list_hardrestrict": 0, "ffc_id_list_hardrestrict_applyurgent": 0,
    "flow_picking_enable": 1, "customize": True, "flow_pick_mode_list": [], "mass_picking_order_qty": 6,
    "max_item_qty_per_mix_task": 30, "display_working_zone_in_pda": 1, "min_item_qty_per_mix_task": 1,
    "allow_change_device": 1, "reset_location_for_new_task": 1, "allow_copy_paste_pda": 1, "skip_confirm": 1,
    "std_complete_info_display": None, "order_structures": "", "order_structure_hardrestrict": 0,
    "order_structure_hardrestrict_applyurgent": 0, "task_min_score": None, "task_min_score_hardrestrict": 0,
    "task_min_score_hardrestrict_applyurgent": 0, "task_min_score_display": "-"}


# ---------- nhập liệu ----------
def _tokens(raw):
    return [t.strip() for t in re.split(r"[\n,;\s]+", raw or "") if t.strip()]


def parse_user_ids(raw):
    return list(dict.fromkeys(int(t) for t in _tokens(raw) if "@" not in t and t.isdigit()))


def parse_emails(raw):
    seen, out = set(), []
    for t in _tokens(raw):
        if "@" in t and t.lower() not in seen:
            seen.add(t.lower()); out.append(t)
    return out


def compute_bits(typ):
    b = BIT_3PL
    if typ != "flow":
        b += BIT_AREA + BIT_DW
    if typ != "dynamic":
        b += BIT_FPZ + BIT_FPG
    return b


# ---------- API ----------
def zone_dropdown(s):
    d = s.request("POST", f"{APPS}/process/outbound/pickingrule/picking_zone_dropdown", {"activity_type_list": [2, 6, 12]})
    zones, clusters = [], {}
    for park in d.get("picking_zone_list") or []:
        for sec in park.get("sector_list") or []:
            for cl in sec.get("zone_cluster") or []:
                for z in cl.get("zone") or []:
                    zones.append(z["zone_id"]); clusters[z["zone_id"]] = cl.get("zone_cluster_name") or ""
    return sorted(set(zones)), clusters


def ops_ids_for_email(s, email):
    from urllib.parse import quote
    d = s.request("GET", f"{APPS}/labor/staffrecord/search_staff_activity?staff_email={quote(email)}&pageno=1&count=20")
    return {r["wms_user_id"] for r in d.get("list", []) if r.get("wms_user_id")}


def search_staff(s, user_ids):
    d = s.request("POST", f"{APPS}/process/outbound/pickingrule/search_mass_adjust_staff_picking_rule",
                  {"user_id_list": user_ids, "select_flow_picker": 0, "pageno": 1, "count": max(len(user_ids), PAGE)})
    rows = d.get("list") or []
    found = {r["user_id"] for r in rows}
    return rows, [u for u in user_ids if u not in found]


def mass_adjust(s, zones, typ, dyn_ids, flow_ids, channels, staff_ids):
    area = typ != "flow"
    p = {"checkbox_bit_set": compute_bits(typ), "zone_hard_restrict": int(area), "zone_hard_restrict_apply_urgent": int(area),
         "channel_id_list": list(channels), "channel_hard_restrict": 0, "channel_hard_restrict_apply_urgent": 0,
         "shop_id_list": [], "shop_hard_restrict": 0, "shop_hard_restrict_apply_urgent": 0, "staff_id_list": staff_ids}
    if area:
        p.update(zone_id_list=zones, cross_zone_level=0, cross_zone_control=0, preferred_area_level=0)
    if typ != "dynamic":
        p.update(flow_pick_working_zone_list=zones, flow_pick_order_group_id_list=list(flow_ids))
    if typ != "flow":
        p["dynamic_wave_order_group_id_list"] = [int(x) for x in dyn_ids]
    return s.request("POST", f"{APPS}/process/outbound/pickingrule/mass_adjust_staff_picking_rule", p)


def build_detail(zones, clusters):
    by, out = {}, []
    for z in zones:
        c = clusters.get(z)
        if not c:
            out.append({"cluster_name": "", "zone_list": [z]})
        else:
            by.setdefault(c, {"cluster_name": c, "zone_list": []})["zone_list"].append(z)
    return list(by.values()) + out


def create_or_update_skill(s, user_id, zones, dyn_ids, flow_ids, channels, rule_id, op_email, clusters):
    now = int(time.time())
    p = dict(PICKER_SKILL_TEMPLATE)
    p.update(user_id=user_id, rule_id=rule_id, user_email=op_email, operator=op_email, email=op_email, ctime=now, mtime=now,
             zones=",".join(zones), channel_id=",".join(channels),
             lane_code_names=",".join(CHANNEL_NAMES.get(c, c) for c in channels),
             setting_group_id_list=list(flow_ids), dynamic_wave_group_list=[{"group_id": int(i)} for i in dyn_ids],
             working_zone_list=zones, working_zone_detail_list=build_detail(zones, clusters))
    return s.request("POST", f"{APPS}/process/outbound/pickerskill/create_picker_skill", p)


def get_rule(s, rule_id):
    d = s.request("GET", f"{APPS}/process/outbound/pickingrule/search_picking_rule?pageno=-1&count=-1")
    r = next((x for x in d.get("list") or [] if x.get("rule_id") == rule_id), None)
    if not r:
        raise ValueError(f'Không thấy Picking Rule "{rule_id}" trong WHS này — kiểm tra Rule ID ở Setting.')
    return r


def assign_flow_only(s, user_id, zones, flow_ids, wave_types, rule_id):
    r = get_rule(s, rule_id)
    nz = lambda k, dflt: dflt if r.get(k) is None else r[k]
    body = {"user_id": int(user_id), "rule_id": r["rule_id"], "email": "", "rule_name": "",
            "flow_picking_enable": 1 if flow_ids else 0, "setting_group_id_list": list(flow_ids),
            "working_zone_list": zones, "customize": nz("customize", False), "flow_pick_mode_list": wave_types,
            "mass_picking_order_qty": nz("mass_picking_order_qty", 5), "max_item_qty_per_mix_task": nz("max_item_qty_per_mix_task", 70),
            "display_working_zone_in_pda": nz("display_working_zone_in_pda", 1), "allow_change_device": nz("allow_change_device", 0),
            "reset_location_for_new_task": nz("reset_location_for_new_task", 1), "allow_copy_paste_pda": nz("allow_copy_paste_pda", 0),
            "update_field_list": [], "dynamic_wave_group_list": [{"group_id": 0}]}
    s.request("POST", f"{APPS}/process/outbound/pickerskill/create_picker_skill", body)
    return body


def verify_flow_only(s, user_id, body):
    d = s.request("POST", f"{APPS}/process/outbound/pickerskill/search_picker_skill",
                  {"user_id_email": str(user_id), "pageno": 1, "count": PAGE})
    row = next((x for x in d.get("list") or [] if x.get("rule_id") == body["rule_id"]), None)
    if not row:
        return [f"không thấy rule {body['rule_id']}"]
    st = lambda a: sorted({str(x) for x in (a or [])})
    zones = [z for c in row.get("working_zone_detail_list") or [] for z in c.get("zone_list") or []]
    dyn = [g.get("group_id") for g in row.get("dynamic_wave_group_list") or [] if g.get("group_id")]
    diff = []
    if st(zones) != st(body["working_zone_list"]): diff.append("Zone")
    if st(row.get("flow_pick_mode_list")) != st(body["flow_pick_mode_list"]): diff.append("Wave Type")
    if st(row.get("setting_group_id_list")) != st(body["setting_group_id_list"]): diff.append("Flow Pick")
    if dyn: diff.append("Dynamic Wave (đang có giá trị, đáng lẽ rỗng)")
    return diff


# ---------- verify sau mass_adjust ----------
def flatten_zones(x):
    """flow_pick_working_zone_list lồng cluster->zone (cấu trúc chưa kiểm chứng): gom phẳng kiểu 'chịu lỗi'."""
    out = []
    for it in x or []:
        if isinstance(it, str):
            out.append(it)
        elif isinstance(it, dict):
            sub = it.get("zone_list") or it.get("zones") or it.get("zone")
            if isinstance(sub, (list, tuple)):
                out += flatten_zones(sub)
            elif isinstance(sub, str):
                out.append(sub)
            elif it.get("zone_id"):
                out.append(it["zone_id"])
    return out


def diff_staff(row, zones, typ, dyn_ids, flow_ids, channels):
    st = lambda a: sorted({str(x) for x in (a or [])})
    flow, other = [], []
    if typ != "dynamic":
        if st(row.get("flow_pick_order_group_id_list")) != st(flow_ids):
            flow.append(f"Flow Pick Group: cần {st(flow_ids)} / WMS {st(row.get('flow_pick_order_group_id_list'))}")
        if st(flatten_zones(row.get("flow_pick_working_zone_list"))) != st(zones):
            flow.append(f"Flow Pick Zone: cần {st(zones)} / WMS {st(flatten_zones(row.get('flow_pick_working_zone_list')))}")
    if typ != "flow":
        got = [g.get("group_id") for g in row.get("dynamic_wave_order_group_list") or []]
        if st(got) != st(dyn_ids):
            other.append(f"Dynamic Wave Group: cần {st(dyn_ids)} / WMS {st(got)}")
    if st(row.get("channel_id_list")) != st(channels):
        other.append(f"Preferred 3PL: cần {st(channels)} / WMS {st(row.get('channel_id_list'))}")
    if typ != "flow" and st(row.get("zone_id_list")) != st(zones):
        other.append(f"Preferred Area: cần {st(zones)} / WMS {st(row.get('zone_id_list'))}")
    return flow, other


class Ctx:
    """log(level, text) level: info|ok|warn|err ; ask(kind, prefill) -> giá trị hoặc None (Hủy)."""
    def __init__(self, log, ask, save_operator=None, sleep=time.sleep):
        self.log, self.ask, self.save_operator, self.sleep = log, ask, save_operator, sleep


TYPE_LABEL = {"both": "Both", "dynamic": "Only Dynamic", "flow": "Only Flow"}


def run_assign(s, req, ctx):
    zones, typ, wave = req["zones"], req["type"], req["wave"]
    dyn_ids, flow_ids, channels = wave["dyn_ids"], wave["flow_ids"], wave["channels"]
    clusters, rule_id = req.get("clusters") or {}, req.get("rule_id") or "Pick0452"
    uids, emails = parse_user_ids(req["raw"]), parse_emails(req["raw"])
    log = ctx.log
    if not zones:
        return log("err", "Chưa chọn Zone.")
    if not uids and not emails:
        return log("err", "Chưa nhập Ops ID hoặc Email.")
    if typ != "flow" and not dyn_ids:
        return log("err", f"Nhóm '{wave['name']}' chưa có Dynamic group — vào Setting.")
    if typ != "dynamic" and not flow_ids:
        return log("err", f"Nhóm '{wave['name']}' chưa có Flow group — vào Setting.")

    if emails:
        log("info", f"Tra cứu Ops ID cho {len(emails)} Email...")
        for em in emails:
            ids = ops_ids_for_email(s, em)
            if len(ids) == 1:
                uid = next(iter(ids)); log("ok", f"   {em} → Ops ID {uid}")
                if uid not in uids: uids.append(uid)
            elif ids:
                log("warn", f"   {em}: nhiều Ops ID khác nhau {sorted(ids)} — bỏ qua, nhập Ops ID trực tiếp")
            else:
                log("warn", f"   {em}: không tìm thấy (chưa có hoạt động nào?) — nhập Ops ID trực tiếp")
    if not uids:
        return log("err", "Không có Ops ID nào để gán.")

    log("info", f"Tra cứu staff_id cho {len(uids)} Ops ID...")
    staff, not_found = search_staff(s, uids)
    if staff:
        mass_adjust(s, zones, typ, dyn_ids, flow_ids, channels, [r["staff_id"] for r in staff])
        log("ok", f"Set thành công: Zone={','.join(zones)} · Wave={wave['name']} · {TYPE_LABEL[typ]} · {len(staff)} NV")
        ctx.sleep(0.8)
        again, _ = search_staff(s, [r["user_id"] for r in staff])
        by_uid = {r["user_id"]: r for r in again}
        bad_flow = []
        for r in staff:
            name = r.get("local_staff_name") or r["user_id"]
            row = by_uid.get(r["user_id"])
            if not row:
                log("warn", f"{name} ({r['user_id']}): không đọc lại được để verify"); continue
            fd, od = diff_staff(row, zones, typ, dyn_ids, flow_ids, channels)
            if not fd and not od:
                log("ok", f"{name} ({r['user_id']}): khớp đúng")
            else:
                log("err", f"{name} ({r['user_id']}): LỆCH")
                for line in fd + od:
                    log("err", f"   {line}")
                if fd:
                    bad_flow.append(row)
        if bad_flow:
            _fix_flow(s, req, ctx, bad_flow, zones, typ, dyn_ids, flow_ids, channels, rule_id, clusters)
    if not_found:
        _fallback(s, req, ctx, not_found, typ, zones, flow_ids, rule_id)


def _fix_flow(s, req, ctx, rows, zones, typ, dyn_ids, flow_ids, channels, rule_id, clusters):
    log = ctx.log
    if typ == "flow":
        log("warn", "Only Flow: API sửa lỗi luôn set kèm Dynamic Wave (giới hạn của API).")
    op = req.get("operator_email") or ctx.ask("operator_email", req.get("prefill_email", ""))
    if not op:
        return log("warn", "Bỏ qua bước sửa lỗi Flow Pick (chưa có email operator).")
    if ctx.save_operator:
        ctx.save_operator(op)
    log("info", f"Sửa Flow Pick qua Picker Skill cho {len(rows)} NV...")
    for r in rows:
        create_or_update_skill(s, r["user_id"], zones, dyn_ids, flow_ids, channels, rule_id, op, clusters)
    ctx.sleep(0.8)
    again, _ = search_staff(s, [r["user_id"] for r in rows])
    fixed = still = 0
    for row in again:
        fd, _o = diff_staff(row, zones, typ, dyn_ids, flow_ids, channels)
        if fd:
            still += 1; log("err", f"{row.get('local_staff_name') or row['user_id']}: vẫn lệch Flow Pick")
        else:
            fixed += 1
    log("ok" if not still else "warn", f"Sửa lỗi: {fixed} NV đã đúng, {still} NV vẫn lệch.")


def _fallback(s, req, ctx, not_found, typ, zones, flow_ids, rule_id):
    log = ctx.log
    if typ == "dynamic":
        return log("warn", f"Ops ID {not_found}: Kiểm tra lại vì picker này không thể gán only dynamics")
    log("warn", f"Ops ID {not_found}: Operator không thuộc WHS base này; tiếp tục gán Flow Pick.")
    modes = ctx.ask("wave_types", None)
    if not modes:
        return log("warn", "Hủy — không gán gì cho picker ngoài WHS base.")
    for uid in not_found:
        body = assign_flow_only(s, uid, zones, flow_ids, modes, rule_id)
        ctx.sleep(0.8)
        diff = verify_flow_only(s, uid, body)
        if diff:
            log("err", f"{uid}: LỆCH {', '.join(diff)}")
        else:
            names = ",".join(k for k, v in WAVE_TYPES if v in modes)
            log("ok", f"Đã gán Flow Pick (Wave Type: {names}) cho picker {uid}. Không gán Dynamic Wave.")
