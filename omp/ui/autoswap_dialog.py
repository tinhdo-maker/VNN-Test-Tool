import os

from PySide6.QtCore import QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                               QTabWidget, QVBoxLayout, QWidget)

from ..core import autoswap, settings
from .group_board import GroupBoard
from .switch import Switch

DAYS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]


class AutoSwapDialog(QDialog):
    state_changed = Signal(str, str)      # (chữ, màu) cho nhãn cố định ở đầu app

    def __init__(self, host, job_cls):
        super().__init__(host)
        self.setWindowTitle("Cài đặt Auto Swap")
        self.resize(560, 640)
        self.h, self.Job, self.job = host, job_cls, None
        self.conf, self.red, self.whs = autoswap.load_conf(None), set(), None
        self.state = {"last_run": 0, "recent": {}}      # chỉ trong RAM của máy này
        tabs = QTabWidget()
        root = QVBoxLayout(self)
        root.addWidget(tabs)

        def page(title):
            w = QWidget()
            tabs.addTab(w, title)
            return QVBoxLayout(w)

        # thanh gạt nằm ở tab Setting; không lưu nên mở app luôn tắt
        self.switch = Switch()
        self.switch.toggled.connect(self.toggled)

        main = page("Chung")
        main.addWidget(QLabel("Auto Swap chạy trên 1 máy duy nhất cho mỗi kho — chỉ bật ở máy đó, các máy khác để tắt."))
        form = QFormLayout()
        self.max = QSpinBox()
        self.max.setRange(1, 10)
        self.max.setValue(3)
        self.max.editingFinished.connect(lambda: self.patch(max=self.max.value()))
        host.setting.email.editingFinished.connect(self.save_email)
        form.addRow("Email WMS", host.setting.email)
        form.addRow("Số người tối đa mỗi lượt", self.max)
        main.addLayout(form)
        self.dry = QCheckBox("Chỉ gợi ý (không ghi lên WMS)")
        self.dry.setChecked(True)
        self.dry.toggled.connect(lambda _c: self.emit_state())
        self.status = QLabel("Đang tắt")
        self.status.setWordWrap(True)
        self.summary = QLabel()
        self.log = QPlainTextEdit(readOnly=True)
        row = QHBoxLayout()
        b1, b2 = QPushButton("Mở log hôm nay"), QPushButton("Mở thư mục log")
        b1.clicked.connect(self.open_today)
        b2.clicked.connect(self.open_folder)
        row.addWidget(b1)
        row.addWidget(b2)
        for w in (self.dry, self.status, self.summary):
            main.addWidget(w)
        main.addLayout(row)
        main.addWidget(self.log)

        lay = page("Ca làm")
        form = QFormLayout()
        lay.addWidget(QLabel("Giờ vào ca, cách nhau bằng dấu phẩy (2-3 ca/ngày)"))
        self.shifts = [QLineEdit(autoswap.DEFAULT_SHIFTS) for _ in DAYS]
        for d, e in zip(DAYS, self.shifts):
            form.addRow(d, e)
            e.editingFinished.connect(lambda: self.patch(shifts=[x.text() for x in self.shifts]))
        lay.addLayout(form)
        lay.addStretch()

        lay = page("Không swap")
        self.search = QLineEdit(placeholderText="Tìm theo tên hoặc mail")
        self.search.textChanged.connect(lambda _t: self.fill())
        self.people, self.zones = QListWidget(), QListWidget()
        for w in (QLabel("Tick = KHÔNG swap picker này"), self.search, self.people, QLabel("Tick = KHÔNG swap zone này"), self.zones):
            lay.addWidget(w)
        self.people.itemChanged.connect(lambda it: self.ticked("no_pickers", it))
        self.zones.itemChanged.connect(lambda it: self.ticked("no_zones", it))

        self.board = GroupBoard()
        self.board.save.connect(lambda g: self.patch(groups=g))
        page("Nhóm ưu tiên").addWidget(self.board)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("OK")
        bb.button(QDialogButtonBox.Cancel).setText("Đóng")
        bb.accepted.connect(self.save_all)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.beat)
        self.timer.start(60000)
        self.emit_state()

    # ---------- cài đặt cục bộ theo kho ----------
    def sync_whs(self):
        if self.whs == self.h.whs:
            return
        self.whs, self.red = self.h.whs, set()
        self.state = {"last_run": 0, "recent": {}}
        self.conf = autoswap.load_conf(self.whs)
        self.board.dirty = False
        self.max.setValue(self.conf["max"])
        for e, text in zip(self.shifts, self.conf["shifts"]):
            e.setText(text)
        self.show_log()

    def open_dialog(self):
        self.sync_whs()
        self.fill()
        self.show_log()
        self.show()
        self.raise_()

    def patch(self, **kw):
        self.sync_whs()
        self.conf.update(kw)
        if self.whs:
            autoswap.save_conf(self.whs, self.conf)

    def save_all(self):
        self.sync_whs()
        if not self.whs:
            return self.status.setText("Chưa lưu được: đăng nhập WMS và chọn kho trước")
        self.save_email()
        kw = {"max": self.max.value(), "shifts": [e.text() for e in self.shifts]}
        if self.board.dirty:
            kw["groups"] = self.board.data()
            self.board.dirty = False
        self.patch(**kw)
        self.accept()

    def save_email(self):
        self.h.cfg["user_email"] = self.h.setting.email.text().strip()
        if self.h.whs:
            settings.save(self.h.whs, self.h.cfg)

    def ticked(self, field, it):
        cur = set(self.conf.get(field, []))
        (cur.add if it.checkState() == Qt.Checked else cur.discard)(it.data(Qt.UserRole))
        self.patch(**{field: sorted(cur)})

    # ---------- bật / tắt ----------
    def toggled(self, on):
        self.red = set()
        if on:
            self.sync_whs()
            ask = QMessageBox.question(
                self, "Bật Auto Swap",
                f"Chỉ bật Auto Swap trên 1 máy cho kho {self.h.whs or '?'}.\nCác máy khác trong kho này đã tắt chưa?\n"
                + ("Chế độ hiện tại: chỉ gợi ý (không ghi lên WMS)." if self.dry.isChecked()
                   else "Chế độ hiện tại: GHI LÊN WMS (đổi zone picker thật)."))
            if ask != QMessageBox.Yes:
                self.switch.blockSignals(True)
                self.switch.setChecked(False)
                self.switch.blockSignals(False)
                self.emit_state()
                return
            self.emit_state()
            return self.beat()
        self.status.setText("Đang tắt")
        self.emit_state()

    def emit_state(self):
        if not self.switch.isChecked():
            self.state_changed.emit("Auto Swap: TẮT", "#8E8E93")
        elif self.dry.isChecked():
            self.state_changed.emit("Auto Swap: BẬT — chỉ gợi ý (không ghi WMS)", "#E08A00")
        else:
            self.state_changed.emit("Auto Swap: BẬT — máy này đang ghi lên WMS", "#1B8E3E")

    # ---------- chạy ----------
    def beat(self):
        h = self.h
        self.sync_whs()
        if not self.switch.isChecked() or not h.whs or (self.job and self.job.isRunning()):
            return
        o = {"dry": self.dry.isChecked()}
        whs, cfg, red, conf, st = h.whs, h.cfg, self.red, self.conf, self.state
        self.job = self.Job(lambda p: autoswap.run_cycle(h.session, whs, cfg, o, h.cache.ops, red, p, conf, st))
        self.job.done.connect(self.on_done)
        self.job.failed.connect(lambda m: self.status.setText(f"Lỗi, không swap: {m}"))
        self.job.start()

    def on_done(self, res):   # không đặt tên 'done': trùng QDialog.done làm nút X bị lỗi
        if self.switch.isChecked():
            self.status.setText(res["status"])
            self.red = res["red"]
            for line in res["lines"]:
                self.log.appendPlainText(line)
            self.update_summary()

    # ---------- log cục bộ ----------
    def update_summary(self):
        if self.whs:
            n, k = autoswap.summary(self.whs)
            self.summary.setText(f"Hôm nay (kho {self.whs}): {k} lượt chuyển thành công · {n} picker")

    def show_log(self):
        self.log.clear()
        if not self.whs:
            return
        for r in autoswap.read_log(self.whs)[-200:]:
            if len(r) >= 6:
                self.log.appendPlainText(f"{r[0]} {r[1]} [{r[2]}] {r[3]} → {r[4]}: {r[5]}")
        self.update_summary()

    def open_today(self):
        path = autoswap.log_path(self.whs) if self.whs else None
        if not path or not path.exists():
            return self.status.setText("Hôm nay chưa có log (chưa có lượt chuyển nào được ghi)")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def open_folder(self):
        autoswap.LOG_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(autoswap.LOG_DIR)))

    # ---------- danh sách không swap ----------
    def fill(self):
        self.sync_whs()
        self.board.load(self.h.cfg.get("catalog", {}).get("zones", []), self.conf.get("groups", []))
        snap = self.h.snap or {}
        names = {p["email"]: p["name"] for v in snap.get("pickers", {}).get("total", {}).values() for p in v["list"]}
        q = self.search.text().lower()
        off = set(self.conf.get("no_pickers", []))
        people = [(em, f"{names.get(em, '(không đang pick)')}  ·  {em}") for em in sorted(set(names) | off)]
        zones = [(z, z) for z in self.h.cfg.get("catalog", {}).get("zones", [])]
        for lw, rows, ticked in ((self.people, [r for r in people if q in r[1].lower()], off),
                                 (self.zones, zones, set(self.conf.get("no_zones", [])))):
            pos = lw.verticalScrollBar().value()
            lw.blockSignals(True)
            lw.clear()
            for value, text in rows:
                it = QListWidgetItem(text)
                it.setData(Qt.UserRole, value)
                it.setCheckState(Qt.Checked if value in ticked else Qt.Unchecked)
                lw.addItem(it)
            lw.blockSignals(False)
            lw.verticalScrollBar().setValue(pos)
