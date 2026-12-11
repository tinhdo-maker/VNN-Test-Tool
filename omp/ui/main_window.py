import time

from PySide6.QtCore import QThread, QTimer, Signal, Qt
import json
from datetime import datetime

from PySide6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from .. import updater
from ..core import api, assign, settings, settings_io
from ..core.fetcher import Cache, run_refresh
from ..core.session import WmsSession
from ..version import APP_NAME, CURRENT_VERSION
from .assign_panel import AssignPanel
from .autoswap_dialog import AutoSwapDialog
from .cot_tab import CotTab
from .picker_tab import PickerTab
from .setting_tab import SettingTab
from .theme import get_pal, qss


class Job(QThread):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


def _page(w):
    """Bọc 1 tab trong khung cuộn: nội dung tab (chữ dài, bảng rộng...) không được ép cửa sổ đổi kích thước;
    cửa sổ nhỏ hơn nội dung thì hiện thanh cuộn thay vì tự nới/co."""
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setWidget(w)
    return sa


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{CURRENT_VERSION}")
        self.resize(1280, 780)
        self.setMinimumSize(900, 560)      # khung cố định: chỉ người dùng tự kéo; app không tự đổi kích thước/vị trí
        self.whs, self.snap, self.job, self.sync_job = None, None, None, None
        self.cfg = settings.load(None)
        self.cache = Cache()
        self.countdown, self.busy_text = 0, ""
        self.session = WmsSession(settings.APP_DIR / "chrome_profile")
        settings.APP_DIR.mkdir(parents=True, exist_ok=True)
        self.session.start()

        self.tabs = QTabWidget()
        self.picker = PickerTab()
        self.setting = SettingTab()
        self.cot = CotTab(self)
        self.tabs.addTab(_page(self.picker), "Picker Manager")
        self.tabs.addTab(_page(self.cot), "⚡ COT (Intra)")
        self.tabs.addTab(_page(self.setting), "Setting")
        self.setCentralWidget(self.tabs)
        self.chrome_hidden = False
        self.swap = AutoSwapDialog(self, Job)
        gear = QPushButton("⚙")
        gear.setFixedSize(34, 31)
        gear.setStyleSheet("QPushButton{background:transparent;color:#7A8699;font-size:17px;padding:0;"
                           "border:1px solid rgba(128,128,128,45);border-radius:8px;}"
                           "QPushButton:hover{background:rgba(128,128,128,30);}")
        gear.clicked.connect(self.swap.open_dialog)
        for w in (self.swap.switch, gear):
            self.setting.swap_row.addWidget(w)
        self.setting.swap_row.addStretch()
        # dòng chữ cố định góc phải, ngay dưới các nút thu nhỏ / phóng to / đóng của cửa sổ
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(0, 2, 10, 0)
        tl.addStretch()
        self.swap_state = QLabel()                      # nhãn trạng thái Auto Swap, nhìn là biết máy nào đang ghi WMS
        tl.insertWidget(0, self.swap_state)
        self.swap.state_changed.connect(
            lambda text, color: (self.swap_state.setText(text),
                                 self.swap_state.setStyleSheet(f"color:{color};font-weight:bold;")))
        self.swap.emit_state()
        self.chrome_link = QLabel()
        self.chrome_link.setCursor(Qt.PointingHandCursor)
        self.chrome_link.linkActivated.connect(lambda _u: self.set_chrome(not self.chrome_hidden))
        tl.addWidget(self.chrome_link)
        self.setMenuWidget(top)
        self._chrome_text()

        # Panel Assign (ẩn/hiện bên phải) — phần duy nhất ghi lên WMS
        self.assign = AssignPanel(self)
        self.dock = QDockWidget("Assign (ghi lên WMS)", self)
        self.dock.setWidget(self.assign)
        self.dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        # thanh tiêu đề tự dựng: có nút ">>" để thu panel vào bên phải (không cần bấm lại nút Assign)
        bar = QWidget()
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 4, 4, 4)
        title = QLabel("Assign (ghi lên WMS)")
        title.setStyleSheet("font-weight:bold;")
        b_fold = QPushButton(">>")
        b_fold.setFixedWidth(40)
        b_fold.setCursor(Qt.PointingHandCursor)
        b_fold.setToolTip("Thu panel Assign vào bên phải")
        b_fold.clicked.connect(lambda: self.set_assign(False))
        bl.addWidget(title, 1)
        bl.addWidget(b_fold)
        self.dock.setTitleBarWidget(bar)
        self.addDockWidget(Qt.RightDockWidgetArea, self.dock)
        self.dock.hide()
        self._assign_open = False           # người dùng muốn mở panel hay không (panel chỉ hiện ở tab Picker Manager)
        self.tabs.currentChanged.connect(lambda _i: self._sync_dock())

        self.picker.refresh_requested.connect(self.refresh)
        self.picker.toggle_assign.connect(self.toggle_assign)
        self.setting.saved.connect(self.on_saved)
        self.setting.theme_preview.connect(self.preview_theme)
        self.setting.sync_requested.connect(self.sync)
        self.setting.export_requested.connect(self.export_settings)
        self.setting.import_requested.connect(self.import_settings)
        self.apply_cfg()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        QTimer.singleShot(4000, lambda: updater.check(self))

    def _chrome_text(self):
        text = "Hiện Chrome" if self.chrome_hidden else "Ẩn Chrome"
        self.chrome_link.setText(f'<a href="#" style="color:#3B82F6;font-weight:bold;text-decoration:underline">{text}</a>')

    def set_chrome(self, hide):
        try:
            self.session.request("WINDOW", "", hide, timeout=15)
        except Exception as e:  # noqa: BLE001
            return QMessageBox.warning(self, "Chrome", str(e))
        self.chrome_hidden = hide
        self._chrome_text()

    def toggle_assign(self):
        """Nút "Assign" ở tab Picker Manager: mở/thu panel."""
        self.set_assign(not self._assign_open)

    def set_assign(self, on):
        self._assign_open = on
        self._sync_dock()

    def _sync_dock(self):
        """Panel Assign chỉ hiện ở tab Picker Manager (tab 0); sang COT / Setting thì ẩn, quay lại thì hiện lại nếu đang mở.
        KHÔNG đổi kích thước/vị trí cửa sổ: panel lấy chỗ từ vùng tab bên trái."""
        show = self._assign_open and self.tabs.currentIndex() == 0
        if show == self.dock.isVisible():
            return
        if not show:
            return self.dock.hide()
        self.dock.show()
        self.resizeDocks([self.dock], [max(380, min(520, self.width() * 2 // 5))], Qt.Horizontal)

    # ---------- cấu hình ----------
    def paint(self, theme, color):
        """Áp màu cho toàn app (stylesheet + các thẻ vẽ riêng ở tab Picker/COT)."""
        QApplication.instance().setStyleSheet(qss(theme, color))
        self.cot.set_palette(get_pal(theme, color))

    def preview_theme(self, theme, color):
        self.paint(theme, color)
        self.picker.set_config({**self.cfg, "theme": theme, "theme_color": color})

    def apply_cfg(self):
        self.paint(self.cfg["theme"], self.cfg.get("theme_color"))
        self.picker.set_config(self.cfg)
        self.cot.reload_windows()
        self.setting.set_config(self.cfg)
        self.assign.set_config(self.cfg)

    def save_operator_email(self, email):
        self.cfg["operator_email"] = email
        settings.save(self.whs, self.cfg)

    def on_saved(self, cfg):
        old = settings.structure_signature(self.cfg)
        self.cfg = cfg
        settings.save(self.whs, cfg)
        self.paint(cfg["theme"], cfg.get("theme_color"))
        self.picker.set_config(cfg)
        self.assign.set_config(cfg)
        if settings.structure_signature(cfg) != old:
            self.refresh()

    # ---------- export / import cài đặt (đồng bộ nhiều máy) ----------
    def export_settings(self):
        cfg = self.setting.current_config()
        if cfg is None:
            return
        name = f"omp_settings_{self.whs or 'kho'}_{datetime.now():%Y%m%d_%H%M}.json"
        path, _ = QFileDialog.getSaveFileName(self, "Export cài đặt", name, "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(settings_io.export_payload(cfg, self.whs, CURRENT_VERSION), f, ensure_ascii=False, indent=2)
        except OSError as e:
            return QMessageBox.critical(self, "Export", f"Không ghi được file: {e}")
        QMessageBox.information(self, "Export", f"Đã export cài đặt:\n{path}\n\nGửi file này sang máy khác rồi bấm Import cài đặt.")

    def import_settings(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import cài đặt", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                new, file_whs = settings_io.parse_import(json.load(f), self.cfg)
        except (OSError, ValueError) as e:   # json.JSONDecodeError là ValueError
            return QMessageBox.critical(self, "Import", f"File không hợp lệ: {e}")
        warn = ""
        if file_whs and self.whs and file_whs != self.whs:
            warn = f"\n\nCHÚ Ý: file xuất từ kho {file_whs}, còn app đang ở kho {self.whs}."
        if QMessageBox.question(self, "Import cài đặt",
                                f"Ghi đè toàn bộ cài đặt của kho {self.whs or ''} bằng file này?\n"
                                f"(Email đăng nhập và giao diện light/dark của máy này được giữ nguyên.){warn}") != QMessageBox.Yes:
            return
        self.setting.set_config(new)
        self.on_saved(new)
        QMessageBox.information(self, "Import", "Đã import và áp dụng cài đặt.")

    # ---------- vòng lặp ----------
    def tick(self):
        s = self.session
        if s.state != "ready":
            if self.chrome_hidden and s.state in ("login", "need_whs"):
                self.set_chrome(False)      # cần đăng nhập / chọn kho thì tự hiện lại
            msg = {"starting": "Đang mở Chrome...", "login": "Đăng nhập WMS trong cửa sổ Chrome vừa mở",
                   "need_whs": "Hãy chọn kho trên WMS", "closed": f"Chrome đã đóng — mở lại app. {s.error}"}
            self.picker.set_status(msg.get(s.state, s.state))
            return
        if s.whs and s.whs != self.whs:
            self.on_whs(s.whs)
            return
        if self.job and self.job.isRunning():
            self.picker.set_status(f"Kho {self.whs} · đang lấy dữ liệu: {self.busy_text}")
            return
        self.countdown -= 1
        if self.countdown <= 0:
            self.refresh()
            return
        up = f"cập nhật {self.picker.stamp(self.snap['ts'])}" if self.snap else "chưa có dữ liệu"
        self.picker.set_status(f"Kho {self.whs} · {up} · làm mới sau {self.countdown}s")

    def on_whs(self, whs):
        self.whs = whs
        self.cfg = settings.load(whs)
        self.cache = Cache(settings.load_json(whs, "opsid", {}))
        self.snap = None
        self.apply_cfg()
        if not (self.cfg["catalog"]["flow"] and self.cfg["catalog"]["zones"]):
            self.sync(then_refresh=True)
        else:
            self.refresh()

    def refresh(self):
        if not self.whs or (self.job and self.job.isRunning()):
            return
        whs, cfg = self.whs, self.cfg
        self.job = Job(lambda prog: run_refresh(self.session, whs, cfg, self.cache, prog,
                                                save_ops=lambda d: settings.save_json(whs, "opsid", d)))
        self.job.progress.connect(lambda t: setattr(self, "busy_text", t))
        self.job.done.connect(self._refreshed)
        self.job.failed.connect(self._refresh_failed)
        self.job.start()

    def _refreshed(self, snap):
        if snap["whs"] != self.whs:
            return
        self.snap = snap
        self.countdown = self.cfg["refresh_min"] * 60
        self.picker.set_snapshot(snap)
        self.swap.fill()
        # Có rule chưa có tên (group mới tạo sau lần Sync trước) -> tự Sync lại 1 lần cho kho này để hiện tên
        if snap.get("unknown_rules") and getattr(self, "_auto_synced", None) != self.whs:
            self._auto_synced = self.whs
            self.sync(then_refresh=True)

    def _refresh_failed(self, msg):
        self.countdown = self.cfg["refresh_min"] * 60
        self.picker.set_status(f"Kho {self.whs} · LỖI: {msg}")

    def sync(self, then_refresh=False):
        if not self.whs or (self.sync_job and self.sync_job.isRunning()):
            return
        whs = self.whs

        def work(prog):
            prog("Sync rule...")
            zones, clusters = assign.zone_dropdown(self.session)
            return {"flow": api.list_flow_groups(self.session), "dyn": api.list_dyn_groups(self.session, whs),
                    "zones": zones, "clusters": clusters}

        self.sync_job = Job(work)
        self.sync_job.done.connect(lambda cat: self._synced(whs, cat, then_refresh))
        self.sync_job.failed.connect(self._refresh_failed)
        self.sync_job.start()

    def _synced(self, whs, cat, then_refresh):
        if whs != self.whs:
            return
        self.cfg["catalog"] = cat
        settings.save(whs, self.cfg)
        self.setting.set_config(self.cfg)
        self.assign.set_config(self.cfg)
        if then_refresh:
            self.refresh()

    def save_cot_windows(self, windows):
        """Lưu khung giờ COT (tab ⚡ COT) vào cài đặt của kho hiện tại."""
        self.cfg["cot_windows"] = windows
        if self.whs:
            settings.save(self.whs, self.cfg)

    def closeEvent(self, e):
        self.session.stop()
        super().closeEvent(e)
