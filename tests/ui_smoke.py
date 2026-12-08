import os, sys, pathlib
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from datetime import datetime
from PySide6.QtWidgets import QApplication
from omp.core import settings
from omp.ui.picker_tab import PickerTab
from omp.ui.setting_tab import SettingTab
from omp.ui.theme import qss

app = QApplication([])
theme = sys.argv[1] if len(sys.argv) > 1 else "light"
cfg = settings.default_config(); cfg["theme"] = theme
cfg["catalog"] = {"flow": [{"id": "F1", "name": "Flow Normal"}, {"id": "F2", "name": "Flow SDD"}],
                  "dyn": [{"id": "5080", "name": "Normal + Intra MSAQ 12#"}]}
cfg["groups"][1]["flow_groups"] = ["F2"]
cfg["catalog"]["zones"] = ["A1", "A2", "B1"]
app.setStyleSheet(qss(theme))
t = PickerTab(); t.resize(1050, 640); t.set_config(cfg)
people = lambda n: [{"email": f"p{i}@x", "name": f"P{i}", "n": 1} for i in range(n)]
snap = {"whs": "VNN", "ts": datetime.now().timestamp(), "warnings": [], "multi": [],
        "raw": {"sdd": {"flow": {"C1": 392, "A1": 176, "CF": 165, "D1": 156, "A2": 105, "E1": 64, "B3": 59, "H": 0},
                        "dyn": {"A2": 3, "E1": 6, "A3": 1}}, "intra": {"flow": {}, "dyn": {}}, "normal": {"flow": {}, "dyn": {}}},
        "pickers": {"sdd": {"C1": {"p": 1.0, "list": people(1)}, "A1": {"p": 3.5, "list": people(3)}, "CF": {"p": 0.5, "list": people(1)},
                            "D1": {"p": 1.0, "list": people(1)}, "A2": {"p": 2.0, "list": people(2)}, "H": {"p": 3.0, "list": people(3)}}},
        "cot": {"sdd": {"time": "14:45", "late": False, "pending": 615, "completion": .4, "top": [
            {"zone": "C1", "flow": 289, "dyn": 0}, {"zone": "E1", "flow": 20, "dyn": 6}]},
            "intra": {"time": "20:00", "late": False, "pending": 427, "completion": .47, "top": []},
            "normal": {"time": "23:59:59", "late": True, "pending": 2357, "completion": .69, "top": []}}}
t.set_snapshot(snap); t.set_status("Kho VNN · cập nhật 14:20:01 · làm mới sau 240s")
t._select("sdd"); t.show(); app.processEvents(); t._reflow(); app.processEvents()
t.grab().save(f"/tmp/picker_{theme}.png")
s = SettingTab(); s.resize(1050, 640); s.set_config(cfg); s.glist.setCurrentRow(1); s.show(); app.processEvents()
s.grab().save(f"/tmp/setting_{theme}.png"); print("ok")

from omp.ui.picker_tab import PickersDialog
d = PickersDialog("Picker zone A2", [("p0@x.com", "P0", 1, "1/1", "SDD"), ("p1@x.com", "P1", 2, "1/2", "SDD")],
                  ["Email", "Tên", "Số zone", "Tính", "Nhóm"])
d.show(); app.processEvents()
d.table._clicked(1, 0)
assert QApplication.clipboard().text() == "p1@x.com", QApplication.clipboard().text()
assert "Đã copy" in d.hint.text()
d.grab().save(f"/tmp/dialog_{theme}.png"); print("copy ok")
