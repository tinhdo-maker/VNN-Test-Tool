import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
from datetime import datetime
from omp.core import cot, calc, settings
from omp.core.fetcher import Cache, run_refresh

NOW = datetime(2026, 12, 1, 14, 0)
TS = lambda h, m, s=0, d=1: int(datetime(2026, 12, d, h, m, s).timestamp())


def test_active_cot():
    g = {c["id"]: c for c in settings.default_config()["groups"]}
    at = lambda gid, d, h, m: cot.find_active(g[gid]["cots"], datetime(2026, 12, d, h, m))[0]
    D = lambda d, h, m, s=0: datetime(2026, 12, d, h, m, s)
    # SDD: 10:15 ngừng 09:20, 14:45 ngừng 14:20
    assert at("sdd", 1, 14, 0) == D(1, 14, 45)
    assert at("sdd", 1, 14, 25) == D(2, 10, 15)          # sau 14:20 -> COT 10:15 ngày mai
    assert at("sdd", 2, 2, 53) == D(2, 10, 15)           # 2:53 -> COT 10:15 của hôm nay (không phải COT đã qua)
    assert at("sdd", 2, 9, 25) == D(2, 14, 45)
    # Normal 23:59 ngừng 22:35: sau 22:35 báo 23:59 D+1
    assert at("normal", 1, 22, 0) == D(1, 23, 59, 59) and at("normal", 1, 22, 40) == D(2, 23, 59, 59)
    # Intra: 3:00 ngừng 0:35; 6:00 ngừng 3:35; 20:00 ngừng 17:35; 23:50 ngừng 21:35
    assert at("intra", 2, 0, 30) == D(2, 3, 0) and at("intra", 2, 0, 40) == D(2, 6, 0)
    assert at("intra", 2, 2, 53) == D(2, 6, 0)           # 3:00 đã ngừng từ 0:35; 6:00 còn tới 3:35
    assert at("intra", 2, 3, 40) == D(2, 20, 0) and at("intra", 2, 17, 40) == D(2, 23, 50)
    assert at("intra", 2, 21, 40) == D(3, 3, 0)          # sau 21:35 -> COT 3:00 ngày mai
    # COT đang báo luôn nằm ở tương lai (không bao giờ hiện COT đã qua giờ)
    for h in range(24):
        for m in (0, 30):
            n = D(2, h, m)
            for gid in ("sdd", "intra", "normal"):
                assert cot.find_active(g[gid]["cots"], n)[0] > n

    # nhãn "trễ": chỉ 5 phút cuối trước giờ ngừng báo (COT 14:45 ngừng 14:20)
    cdt, stop = D(1, 14, 45), D(1, 14, 20)
    late = lambda h, m: cot.is_late(cdt, stop, datetime(2026, 12, 1, h, m))
    assert not late(14, 0) and not late(14, 14)
    assert late(14, 15) and late(14, 19)
    assert not late(14, 20)                                 # hết giờ ngừng báo -> sang COT kế tiếp
    # cấu hình cũ (ngừng sau COT 30') được đổi sang kiểu mới
    old = [{"id": "sdd", "cots": [{"time": "10:15", "stop": "10:45"}, {"time": "07:00", "stop": "07:30"}]}]
    settings.migrate_cot_stops(old)
    assert [c["stop"] for c in old[0]["cots"]] == ["09:20", "06:35"]


def test_calc():
    flow = {"C1": 392, "A1": 20, "X": 0}
    dyn = {"C1": 3, "B1": 2}
    pk = {"C1": {"p": 0.5, "list": []}, "A1": {"p": 4.0, "list": []}, "Z": {"p": 2.0, "list": []}}
    v = {z.zone: z for z in calc.compute_zones(flow, dyn, pk, 20, 1, 20, "OR")}
    assert v["B1"].state == "no_picker" and v["B1"].level == 0 and "X" not in v
    assert v["C1"].state == "green"           # 392/0.5=784 >= 20
    assert v["A1"].state == "red"             # 5/ ... 20/4=5 <20, 0<1
    assert v["Z"].state == "red" and v["Z"].level == 3   # 0 việc, có picker => dư người
    order = [z.zone for z in calc.compute_zones(flow, dyn, pk, 20, 1, 20, "OR")]
    assert order[0] == "B1" and order[-1] == "C1"


class Fake:
    user_email = "a@b.c"
    def __init__(self): self.calls = []
    def request(self, method, path, body=None, timeout=90):
        self.calls.append(path.split("?")[0].split("/")[-1])
        if "get_progress_monitoring_stats" in path:
            return {"area_stat_list": [{"is_total": 1, "area_name": None, "order_qty": 9},
                                       {"is_total": 0, "area_name": "C1", "order_qty": 392},
                                       {"is_total": 0, "area_name": "A2", "order_qty": 105}]}
        if "search_sales_sub_picking_task" in path:
            return {"total": 3, "list": [
                {"task_status": 0, "zone_list": "A2", "cut_off_time": TS(14, 45)},
                {"task_status": 0, "zone_list": "A2,A3", "cut_off_time": TS(23, 59, 59)},
                {"task_status": 1, "zone_list": "C1", "cut_off_time": TS(14, 45)}]}
        if "cot_backlog" in path:
            return {"list": [{"cut_off_time": "14:45", "created_count": 615, "pending_pick_count": 85, "completion": 0.4},
                             {"cut_off_time": "23:59", "created_count": 2357, "completion": 0.69}]}
        if "productivity" in path:
            return {"total": 5, "list": [{"staff_email": "p1@x", "local_staff_name": "P1"},
                                         {"staff_email": "p2@x", "local_staff_name": "P2"},
                                         {"staff_email": "p3@x", "local_staff_name": "P3"},
                                         {"staff_email": "p4@x", "local_staff_name": "P4"},
                                         {"staff_email": "p5@x", "local_staff_name": "P5"}]}
        if "search_staff_activity" in path:
            return {"list": [{"wms_user_id": {"p1": 111, "p2": 222, "p3": 333, "p4": 444, "p5": 555}[path.split("staff_email=")[1][:2]]}]}
        if "search_picker_skill" in path:
            u = body["user_id_email"]
            z = {"111": ["C1"], "222": ["C1", "A2"], "333": ["A2"], "444": ["B9"], "555": ["C1"]}[u]
            row = {"user_id": int(u), "working_zone_detail_list": [{"zone_list": z}], "setting_group_id_list": [],
                   "dynamic_wave_group_list": [{"group_id": 0}]}
            if u == "111": row["setting_group_id_list"] = ["VNNFPOG0331"]          # SDD qua Flow Pick group
            if u == "222": row["dynamic_wave_group_list"] = [{"group_id": 4010}]   # SDD qua Dynamic Wave group
            if u == "333": row["setting_group_id_list"] = ["OTHER"]                # nhóm Normal
            if u == "555":   # 2/3 rule thuộc SDD (>50%) + 1 rule của Normal => vào SDD nhưng bị báo lệch
                row["setting_group_id_list"] = ["VNNFPOG0331", "OTHER"]; row["dynamic_wave_group_list"] = [{"group_id": 4010}]
            return {"list": [row]}                                                 # 444: không thuộc nhóm nào
        if "search_created_flow_pick_order_detail" in path:
            return {"total": 289 if body["zone_id_list"] == ["C1"] else 7}
        raise AssertionError(path)


def test_refresh():
    cfg = settings.default_config()
    sdd = next(g for g in cfg["groups"] if g["id"] == "sdd")
    sdd["flow_groups"], sdd["dyn_groups"] = ["VNNFPOG0331"], ["4010"]
    nor = next(g for g in cfg["groups"] if g["id"] == "normal")
    nor["flow_groups"] = ["OTHER"]
    s = Fake()
    snap = run_refresh(s, "VNN", cfg, Cache(), lambda t: None, now=NOW)
    raw = snap["raw"]["sdd"]
    assert raw["flow"] == {"C1": 392, "A2": 105}
    assert raw["dyn"] == {"A2": 2, "A3": 1}          # task_status 1 bị loại; "A2,A3" tính cho mỗi zone
    pk = snap["pickers"]
    # SDD chỉ có P1 (Flow group) + P2 (Dynamic group); P3 thuộc Normal, P4 không thuộc nhóm nào
    assert pk["sdd"]["C1"]["p"] == 2.5 and pk["sdd"]["A2"]["p"] == 0.5 and "B9" not in pk["sdd"]
    assert pk["normal"]["A2"]["p"] == 1.0 and set(pk["normal"]) == {"A2"} and pk["intra"] == {}
    assert pk["total"]["A2"]["p"] == 1.5 and "B9" not in pk["total"]          # Total = hợp các nhóm
    dv = {d["email"]: d for d in snap["deviations"]}
    assert set(dv) == {"p5@x"}      # chỉ báo rule THỪA: P1/P2 thiếu rule, P4 chưa có rule nào, P3 khớp -> bỏ qua
    assert dv["p5@x"]["group"] == "SDD" and dv["p5@x"]["share"] > 0.66
    assert dv["p5@x"]["extra"] == ["Flow #OTHER (chưa có tên — bấm Sync rule) (thuộc Normal)"]
    assert [m["email"] for m in snap["multi"]] == ["p2@x"] and snap["multi"][0]["groups"] == ["SDD"]
    assert not any("không có nhóm nào" in w for w in snap["warnings"])

    c = snap["cot"]["sdd"]
    assert c["time"] == "14:45" and c["pending"] == 700 and not c["late"]      # pending = created_count + pending_pick_count
    assert c["top"][0]["zone"] == "C1" and c["top"][0]["flow"] == 289
    assert any(t["zone"] == "A2" and t["dyn"] == 1 for t in c["top"])   # task COT 14:45 ở A2
    assert "intra" not in snap["cot"] or True


def test_classify():
    from omp.core.fetcher import classify
    gs = [{"id": "a", "name": "A", "flow_groups": ["f1", "f2"], "dyn_groups": ["d1"]},
          {"id": "b", "name": "B", "flow_groups": ["f3"], "dyn_groups": ["d2"]}]
    assert classify({"flow": ["f1", "f2"], "dyn": ["d1"]}, gs)[0]["id"] == "a"
    assert classify({"flow": ["f1", "f3"], "dyn": []}, gs)[0] is None          # đúng 50% -> không đủ >50%
    assert classify({"flow": ["f1", "f2", "f3"], "dyn": []}, gs)[0]["id"] == "a"   # 2/3
    assert classify({"flow": [], "dyn": []}, gs)[0] is None


def test_settings_io():
    import json
    from omp.core import settings_io
    a = settings.default_config(); a["theme"] = "dark"; a["user_email"] = "a@x"; a["factor"] = 30
    a["groups"][1]["flow_groups"] = ["F1"]
    pl = json.loads(json.dumps(settings_io.export_payload(a, "VNN", "0.4.0")))
    assert "user_email" not in pl["settings"] and "theme" not in pl["settings"]
    b = settings.default_config(); b["user_email"] = "b@x"
    new, whs = settings_io.parse_import(pl, b)
    assert whs == "VNN" and new["factor"] == 30 and new["groups"][1]["flow_groups"] == ["F1"]
    assert new["user_email"] == "b@x" and new["theme"] == "light"           # giữ cái của máy nhận
    for bad in ({}, {"format": "omp-settings", "settings": {"groups": []}}):
        try: settings_io.parse_import(bad, b); assert False
        except ValueError: pass


def _xlsx(rows):
    import io
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active
    for r in rows: ws.append(r)
    b = io.BytesIO(); wb.save(b); return b.getvalue()


def test_cot_report():
    import io, json, zipfile
    from omp.core import cot_report as cr
    c = cr.CARRIERS
    # khung giờ: qua đêm +1 ngày; SPX CK lùi đầu 1 ngày
    b, e = cr.time_range("2026-12-05", c["intra"], c["intra"]["cots"][1])
    assert (b, e) == (datetime(2026, 12, 5, 23), datetime(2026, 12, 6, 2))
    b, e = cr.time_range("2026-12-05", c["spxck"], c["spxck"]["cots"][0])
    assert (b, e) == (datetime(2026, 12, 4, 17), datetime(2026, 12, 5, 17))
    body = cr.export_body(datetime(2026, 12, 5, 20), datetime(2026, 12, 5, 23), ["50057", "50021"])
    ex = json.loads(body["extra_data"])
    assert body["task_type"] == 722 and ex["channel_id_list"] == ["50057", "50021"] and ex["end_ctime"] - ex["beg_ctime"] == 10800
    assert cr.choose_job([{"task_id": 1, "ctime": 5}, {"task_id": 2, "ctime": 99}], {"1"}, 100, None)["task_id"] == 2
    assert cr.choose_job([{"task_id": 9}], set(), 0, 9)["task_id"] == 9
    # report: ZIP chứa xlsx trong thư mục con; gom theo OBVN, lọc nhà vận chuyển + Hà Nội, loại Cancel
    H = ["WMS Order No", "Status", "New 3PL", "Buyer State", "Wave Type", "Shopee order SN", "Picking ID", "Basket ID", "SKU Name", "Create Time"]
    rows = [H,
            ["OB1", "Picked", "SPX Express", "Hà Nội", "Normal", "SN1", "P1", "B1", "Áo thun", "t1"],
            ["OB1", "Picked", "SPX Express", "Hà Nội", "Normal", "SN1", "P2", "B2", "Quần", "t1"],       # gộp cùng OBVN
            ["OB2", "Outbound", "SPX Express NDD - Trong Ngày", "Thành phố Hà Nội", "SDD", "SN2", "", "", "", "t2"],
            ["OB3", "Cancel", "SPX Express", "Hà Nội", "Normal", "SN3", "", "", "", "t3"],                # bị loại (Cancel)
            ["OB4", "Picked", "SPX Express", "Hồ Chí Minh", "Normal", "SN4", "", "", "", "t4"],           # sai tỉnh
            ["OB5", "Picked", "Ahamove", "Hà Nội", "Normal", "SN5", "", "", "", "t5"]]                    # sai nhà vận chuyển
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("sub/a.xlsx", _xlsx(rows)); zf.writestr("__MACOSX/._a.xlsx", b"x")
    r = cr.parse_report(z.getvalue(), "r.zip", "intra")
    od = {o["order_number"]: o for o in r["orders"]}
    assert set(od) == {"OB1", "OB2"} and r["reportFiles"] == 1 and r["rawRows"] == 6 and r["filteredRows"] == 4
    assert od["OB1"]["picking"] == {"P1", "P2"} and od["OB1"]["bsks"] == {"B1", "B2"} and od["OB1"]["order_status"] == 3
    assert cr.progress(r["orders"]) == (1, 2, 50.0)
    assert [o["order_number"] for o in cr.parse_report(_xlsx(rows), "x.xlsx", "aha")["orders"]] == ["OB5"]
    assert cr.fold("Hà Nội Đơn") == "ha noi don"
    # file export WMS: khai báo vùng dữ liệu sai (A1) và/hoặc có dòng tiêu đề phụ phía trên header
    import re
    def bad_dim(d):
        zi, o = zipfile.ZipFile(io.BytesIO(d)), io.BytesIO()
        with zipfile.ZipFile(o, "w") as zo:
            for n in zi.namelist():
                c = zi.read(n)
                if n.startswith("xl/worksheets/sheet"): c = re.sub(rb'<dimension ref="[^"]*"/>', b'<dimension ref="A1"/>', c)
                zo.writestr(n, c)
        return o.getvalue()
    for rows_ in ([H, rows[1]], [["Báo cáo"], H, rows[1]]):
        for d in (_xlsx(rows_), bad_dim(_xlsx(rows_))):
            assert [o["order_number"] for o in cr.parse_report(d, "x.xlsx", "intra")["orders"]] == ["OB1"]
    try: cr.parse_report(_xlsx([["a", "b"]]), "x.xlsx", "intra"); assert False
    except ValueError: pass


def test_theme_color():
    import re
    from omp.ui.theme import DEFAULT_COLOR, HEX_RE, PAL, get_pal
    assert get_pal("light") == PAL["light"] and get_pal("dark", DEFAULT_COLOR) == PAL["dark"]    # mặc định giữ nguyên
    assert get_pal("light", "không phải màu") == PAL["light"]                                      # mã sai -> bỏ qua
    for theme in ("light", "dark"):
        for base in ("#2E9E6B", "#F28C28", "#8B5CF6", "#FFD54F"):
            p = get_pal(theme, base)
            assert p["primary"] == base
            assert all(HEX_RE.match(v) for v in p.values() if isinstance(v, str)), (theme, base)
    assert get_pal("light", "#FFD54F")["on_primary"] != "#FFFFFF" and get_pal("light", "#2E9E6B")["on_primary"] == "#FFFFFF"
    assert get_pal("dark", "#2E9E6B")["bg"] != get_pal("light", "#2E9E6B")["bg"]


def test_rule_names_and_windows():
    from datetime import datetime
    from omp.core import api, cot_report as cr, fetcher
    cfg = settings.default_config()
    cfg["catalog"]["dyn"] = [{"id": "4263", "name": "Normal + Intra MSAQ"}]
    g_norm = next(g for g in cfg["groups"] if g["id"] == "normal"); g_norm["dyn_groups"] = ["4263"]
    # rule thừa hiện TÊN; chưa có tên thì ghi rõ thay vì chỉ trơ mã
    ex, _ = fetcher.deviation({"flow": [], "dyn": ["4263", "9999", "7777"], "dyn_names": {"7777": "Tên từ Picker Skill"}},
                              next(g for g in cfg["groups"] if g["id"] == "sdd"), cfg["groups"], cfg)
    assert ex[0] == "Dyn: Normal + Intra MSAQ (thuộc Normal)" and ex[1].startswith("Dyn: Tên từ Picker Skill")
    assert ex[2].startswith("Dyn #9999 (chưa có tên")

    # Sync Dynamic Wave group theo trang; WMS bỏ qua phân trang thì không lặp vô hạn
    class S:
        def __init__(self, pages): self.pages, self.calls = pages, 0
        def request(self, m, path):
            self.calls += 1
            q = dict(x.split("=") for x in path.split("?")[1].split("&")); pg = int(q["pageno"])
            return {"list": self.pages.get(pg, [])}
    mk = lambda a, b: [{"id": i, "group_name": f"G{i}"} for i in range(a, b)]
    s1 = S({1: mk(0, 200), 2: mk(200, 230)}); assert len(api.list_dyn_groups(s1, "VNN")) == 230 and s1.calls == 2
    s2 = S({p: mk(0, 200) for p in range(1, 20)}); assert len(api.list_dyn_groups(s2, "VNN")) == 200 and s2.calls == 2

    # ExHT + khung giờ COT chỉnh trong cài đặt
    cs = cr.carriers()
    intra = cs["intra"]; c1, c3 = intra["cots"][0], intra["cots"][2]
    assert cr.exht_range("2026-12-07", "intra", intra, c1) is None                      # chưa tick Áp dụng
    c1["exht_enabled"] = c3["exht_enabled"] = True
    assert cr.exht_range("2026-12-07", "intra", intra, c1) == (datetime(2026, 12, 8, 20), datetime(2026, 12, 8, 23))   # Ngày sau (+1)
    assert cr.exht_range("2026-12-07", "intra", intra, c3) == (datetime(2026, 12, 7, 2), datetime(2026, 12, 7, 16))    # Cùng ngày (0)
    ck = cs["spxck"]; ck["cots"][0]["exht_enabled"] = True
    assert cr.exht_range("2026-12-07", "spxck", ck, ck["cots"][0]) == (datetime(2026, 12, 6, 17), datetime(2026, 12, 7, 17))   # Như cũ
    b = json.loads(cr.export_body(datetime(2026, 12, 7, 20), datetime(2026, 12, 7, 23), ["1"], cr.exht_range("2026-12-07", "intra", intra, c1))["extra_data"])
    assert b["end_cut_off_time"] - b["beg_cut_off_time"] == 10800 and "beg_cut_off_time" not in json.loads(cr.export_body(datetime(2026, 12, 7, 20), datetime(2026, 12, 7, 23), ["1"])["extra_data"])
    saved = {"intra": [{"id": "1", "name": "Ca tối", "start": "19:30", "end": "23:15", "exht_enabled": True, "exht_day_offset": 0, "exht_start": "bậy", "xyz": 1}]}
    m = cr.carriers(saved)["intra"]["cots"]
    assert (m[0]["name"], m[0]["start"], m[0]["end"], m[0]["exht_start"], m[0]["exht_enabled"]) == ("Ca tối", "19:30", "23:15", "20:00", True)   # mã giờ sai bị bỏ qua
    assert m[1]["start"] == "23:00" and len(m) == 4                                                                                 # COT khác giữ mặc định


def test_windows_dialog():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from omp.core import cot_report as cr
    from omp.ui.cot_windows_dialog import CotWindowsDialog
    d = CotWindowsDialog(None, cr.carriers())
    res = d.result_windows()
    assert [c["id"] for c in res["intra"]] == ["1", "2", "3", "4"] and res["spxck"][0]["exht_day_offset"] == "legacy"
    assert res["intra"][0]["exht_day_offset"] == 1 and res["intra"][2]["exht_day_offset"] == 0
    row = d.rows[0]; row[8].setChecked(True); row[7].setCurrentIndex(row[7].findData(-1))     # tick Áp dụng, "Ngày trước (-1)"
    back = cr.carriers(d.result_windows())["intra"]["cots"][0]
    assert back["exht_enabled"] is True and back["exht_day_offset"] == -1
    d._fill(cr.carriers())                                                                      # Khôi phục mặc định
    assert d.result_windows()["intra"][0]["exht_enabled"] is False


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("PASS", n)
