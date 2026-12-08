import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from omp.resources import resource_path
from omp.ui.main_window import MainWindow


def _crash(exc_type, exc, tb):
    """Bản --windowed không có console: ghi lỗi ra file để gửi lại."""
    import traceback
    from omp.core.settings import APP_DIR
    APP_DIR.mkdir(parents=True, exist_ok=True)
    (APP_DIR / "error.log").write_text("".join(traceback.format_exception(exc_type, exc, tb)), encoding="utf-8")
    sys.__excepthook__(exc_type, exc, tb)


def main():
    sys.excepthook = _crash
    if sys.platform == "win32":   # để thanh taskbar hiện đúng icon của app (không gộp vào python.exe)
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OutboundMasterPicking.App")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(resource_path("assets/icon.ico")))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
