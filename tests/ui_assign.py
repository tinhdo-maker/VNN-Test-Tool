import os, sys, pathlib
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
from omp.core import settings
from omp.ui.assign_panel import AssignPanel
from omp.ui.theme import qss
app = QApplication([]); theme = sys.argv[1] if len(sys.argv) > 1 else "light"; app.setStyleSheet(qss(theme))
cfg = settings.default_config(); cfg["theme"] = theme
cfg["catalog"]["zones"] = ["A1","A2","A3","B1","B2","C1","C2","CF","D1","E1","H","LC1","PP","SA1"]
host = SimpleNamespace(cfg=cfg, session=SimpleNamespace(state="ready", user_email=""), whs="VNN", save_operator_email=lambda e: None)
p = AssignPanel(host); p.resize(400, 900); p.set_config(cfg)
p.zones.item(1).setCheckState(__import__("PySide6.QtCore").QtCore.Qt.Checked)
p.raw.setPlainText("624416\nabc@spxexpress.vn")
p._log("ok", "Set thành công: Zone=A2 · Wave=SDD · Both · 2 NV"); p._log("err", "P1 (111): LỆCH")
p.show(); app.processEvents(); p.grab().save(f"/tmp/assign_{theme}.png"); print("ok")
