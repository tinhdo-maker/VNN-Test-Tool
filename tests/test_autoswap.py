import os, sys, pathlib, tempfile
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from datetime import datetime
from types import SimpleNamespace
from omp.core import autoswap, settings

TMP = pathlib.Path(tempfile.mkdtemp())
settings.APP_DIR = TMP
autoswap.LOG_DIR = TMP / "autoswap_logs"


def test_conf_and_log():
    assert autoswap.load_conf("VNN")["max"] == 3 and len(autoswap.load_conf("VNN")["shifts"]) == 7
    c = autoswap.load_conf("VNN"); c["max"] = 5; c["no_zones"] = ["A1"]; autoswap.save_conf("VNN", c)
    assert autoswap.load_conf("VNN")["max"] == 5 and autoswap.load_conf("VNN")["no_zones"] == ["A1"]
    assert autoswap.load_conf("OTHER")["max"] == 3                      # mỗi kho một cấu hình riêng
    now = datetime(2026, 12, 11, 9, 30, 0)
    autoswap.append_log("VNN", "a@x", "SDD", "C1", "A2", "OK", "me|pc", now)
    autoswap.append_log("VNN", "a@x", "SDD", "A2", "B1", "Lỗi: x", "me|pc", now)
    autoswap.append_log("VNN", "b@x", "SDD", "C1", "A2", "OK", "me|pc", now)
    assert autoswap.summary("VNN", now) == (2, 2)
    assert len(autoswap.read_log("VNN", now)) == 3
    assert autoswap.read_log("VNN", datetime(2026, 12, 10)) == []
    raw = autoswap.log_path("VNN", now).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and raw.count(b"\xef\xbb\xbf") == 1   # BOM đúng 1 lần để Excel đọc tiếng Việt


def test_run_cycle_local():
    snap = {"warnings": []}
    moves = [{"picker": "a@x", "group": {"name": "SDD"}, "src": "C1", "dst": "A2"},
             {"picker": "b@x", "group": {"name": "SDD"}, "src": "C1", "dst": "A2"}]
    results = iter(["OK", "Bỏ qua: zone/rule vừa thay đổi"])
    autoswap.run_refresh = lambda *a, **k: snap
    autoswap.plan = lambda *a, **k: (moves, {("sdd", "C1")})
    autoswap.do_move = lambda *a, **k: next(results)
    autoswap.in_blackout = lambda *a, **k: False
    session = SimpleNamespace(whs="T1", user_email="me@x")
    cfg = {"user_email": ""}
    conf = autoswap.load_conf("T1")
    # chế độ gợi ý: không ghi log, không đánh dấu cooldown
    st = {"last_run": 0, "recent": {}}
    r = autoswap.run_cycle(session, "T1", cfg, {"dry": True}, {}, set(), lambda t: None, conf, st)
    assert [l.startswith("Gợi ý") for l in r["lines"]] == [True, True] and autoswap.read_log("T1") == [] and not st["recent"]
    # chạy thật: lượt 1 OK được ghi log + cooldown; lượt 2 "Bỏ qua" không ghi log
    st = {"last_run": 0, "recent": {}}
    r = autoswap.run_cycle(session, "T1", cfg, {"dry": False}, {}, set(), lambda t: None, conf, st)
    assert autoswap.summary("T1") == (1, 1) and list(st["recent"]) == ["a@x"]
    assert "ghi lên WMS" in r["status"]
    # gọi lại ngay: chưa tới 7.5 phút -> chờ, không cân
    r2 = autoswap.run_cycle(session, "T1", cfg, {"dry": False}, {}, set(), lambda t: None, conf, st)
    assert "chờ lượt cân" in r2["status"] and r2["lines"] == []
    # đổi kho giữa chừng: không ghi
    st = {"last_run": 0, "recent": {}}
    results2 = iter(["OK", "OK"]); autoswap.do_move = lambda *a, **k: next(results2)
    session.whs = "OTHER"
    r3 = autoswap.run_cycle(session, "T1", cfg, {"dry": False}, {}, set(), lambda t: None, conf, st)
    assert r3["lines"] == []
    # dữ liệu thiếu: bỏ lượt
    snap["warnings"] = ["Flow X: lỗi"]; st = {"last_run": 0, "recent": {}}; session.whs = "T1"
    assert "thiếu" in autoswap.run_cycle(session, "T1", cfg, {"dry": False}, {}, set(), lambda t: None, conf, st)["status"]


def test_dialog_toggle():
    from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QWidget
    app = QApplication.instance() or QApplication([])
    from omp.ui.autoswap_dialog import AutoSwapDialog
    host = QWidget(); host.setting = SimpleNamespace(email=QLineEdit()); host.cfg = {"catalog": {"zones": ["A1"]}, "user_email": ""}
    host.whs, host.snap, host.session, host.cache = "T2", None, SimpleNamespace(whs="T2", user_email=""), SimpleNamespace(ops={})
    d = AutoSwapDialog(host, lambda fn: SimpleNamespace(isRunning=lambda: False, done=SimpleNamespace(connect=lambda f: None),
                                                        failed=SimpleNamespace(connect=lambda f: None), start=lambda: None))
    states = []
    d.state_changed.connect(lambda t, c: states.append(t))
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
    d.switch.setChecked(True)                                    # trả lời "chưa" -> tự gạt về tắt
    assert not d.switch.isChecked() and states[-1] == "Auto Swap: TẮT"
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    d.switch.setChecked(True)
    assert d.switch.isChecked() and "chỉ gợi ý" in states[-1]
    d.dry.setChecked(False)
    assert "ghi lên WMS" in states[-1]
    d.switch.setChecked(False); assert states[-1] == "Auto Swap: TẮT"
    d.max.setValue(6); d.max.editingFinished.emit()
    assert autoswap.load_conf("T2")["max"] == 6                  # lưu cục bộ, không cần Sheet


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("PASS", n)
