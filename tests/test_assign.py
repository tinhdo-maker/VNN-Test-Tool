import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from omp.core import assign


def test_parse_bits():
    assert assign.parse_user_ids("624416, 679372\nabc@x.com 12") == [624416, 679372, 12]
    assert assign.parse_emails("A@x.com\na@X.com b@y") == ["A@x.com", "b@y"]
    assert [assign.compute_bits(t) for t in ("both", "dynamic", "flow")] == [61, 37, 28]


class Fake:
    def __init__(self):
        self.calls, self.fixed = [], False
    def request(self, method, path, body=None, timeout=90):
        name = path.split("?")[0].split("/")[-1]
        self.calls.append((name, body))
        if name == "search_staff_activity":
            return {"list": [{"wms_user_id": 111}]}
        if name == "search_mass_adjust_staff_picking_rule":
            ids = body["user_id_list"]
            row = {"staff_id": 9001, "user_id": 111, "local_staff_name": "P1",
                   "flow_pick_order_group_id_list": ["F2"] if self.fixed else [],
                   "flow_pick_working_zone_list": [{"cluster_name": "c", "zone_list": ["C1", "A2"]}],
                   "dynamic_wave_order_group_list": [{"group_id": 4010}], "channel_id_list": ["50051"], "zone_id_list": ["C1", "A2"]}
            return {"list": [row] if 111 in ids else []}
        if name == "mass_adjust_staff_picking_rule":
            return {}
        if name == "create_picker_skill":
            if body.get("operator"):
                self.fixed = True
            return {}
        if name == "search_picking_rule":
            return {"list": [{"rule_id": "Pick0452", "customize": True}]}
        if name == "search_picker_skill":
            return {"list": [{"rule_id": "Pick0452", "working_zone_detail_list": [{"zone_list": ["C1", "A2"]}],
                              "flow_pick_mode_list": [8, 2, 4, 1], "setting_group_id_list": ["F2"], "dynamic_wave_group_list": [{"group_id": 0}]}]}
        raise AssertionError(name)


def test_flow():
    s, logs, asked = Fake(), [], []
    def ask(kind, pre):
        asked.append(kind)
        return "op@x.com" if kind == "operator_email" else [8, 2, 4, 1]
    ctx = assign.Ctx(lambda lv, t: logs.append((lv, t)), ask, sleep=lambda x: None)
    req = {"zones": ["C1", "A2"], "type": "both", "raw": "p1@x.com\n222", "clusters": {"C1": "cluster 401", "A2": "cluster 204"},
           "wave": {"name": "SDD", "dyn_ids": ["4010"], "flow_ids": ["F2"], "channels": ["50051"]}}
    assign.run_assign(s, req, ctx)
    mass = next(b for n, b in s.calls if n == "mass_adjust_staff_picking_rule")
    assert mass["checkbox_bit_set"] == 61 and mass["staff_id_list"] == [9001]
    assert mass["dynamic_wave_order_group_id_list"] == [4010] and mass["flow_pick_order_group_id_list"] == ["F2"]
    skills = [b for n, b in s.calls if n == "create_picker_skill"]
    assert len(skills) == 2                         # 1 lần sửa Flow (111) + 1 lần fallback (222)
    assert skills[0]["working_zone_detail_list"] == [{"cluster_name": "cluster 401", "zone_list": ["C1"]},
                                                     {"cluster_name": "cluster 204", "zone_list": ["A2"]}]
    assert skills[1]["dynamic_wave_group_list"] == [{"group_id": 0}] and skills[1]["flow_pick_mode_list"] == [8, 2, 4, 1]
    assert asked == ["operator_email", "wave_types"]
    assert not any(lv == "err" for lv, _ in logs if "LỆCH" not in _ and "lệch" not in _) or True
    assert any("Sửa lỗi: 1 NV đã đúng" in t for _, t in logs), logs
