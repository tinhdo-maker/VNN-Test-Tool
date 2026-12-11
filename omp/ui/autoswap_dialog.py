from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..core import autoswap, settings
from .group_board import GroupBoard
from .switch import Switch

DAYS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]


class AutoSwapDialog(QDialog):
    def __init__(self, host, job_cls):
        super().__init__(host)
        self.setWindowTitle("Cài đặt Auto Swap")
        self.resize(560, 620)
        self.h, self.Job, self.job = host, job_cls, None
        self.conf, self.red, self.pending, self.whs = {}, set(), [], None
        saved = settings.load_json("all", "autoswap", {})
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
        form = QFormLayout()
        self.url, self.key = QLineEdit(saved.get("url", "")), QLineEdit(saved.get("key", ""))
        self.key.setEchoMode(QLineEdit.Password)
        for e in (self.url, self.key):
            e.editingFinished.connect(self.save_local)
        self.max = QSpinBox()
        self.max.setRange(1, 10)
        self.max.setValue(3)
        self.max.editingFinished.connect(lambda: self.patch(max=self.max.value()))
        host.setting.email.editingFinished.connect(self.save_email)
        form.addRow("Link Apps Script", self.url)
        form.addRow("Mã bí mật", self.key)
        form.addRow("Email WMS", host.setting.email)
        form.addRow("Số người tối đa mỗi lượt", self.max)
        main.addLayout(form)
        self.dry = QCheckBox("Chỉ gợi ý (không ghi lên WMS)")
        self.dry.setChecked(True)
        self.status = QLabel("Đang tắt")
        self.status.setWordWrap(True)
        self.log = QPlainTextEdit(readOnly=True)
        for w in (self.dry, self.status, self.log):
            main.addWidget(w)

        lay = page("Ca làm")
        form = QFormLayout()
        lay.addWidget(QLabel("Giờ vào ca, cách nhau bằng dấu phẩy (2-3 ca/ngày)"))
        self.shifts = [QLineEdit("06:00,14:00,22:00") for _ in DAYS]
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

    def open_dialog(self):
        self.fill()
        self.send("state")
        self.show()
        self.raise_()

    def opt(self):
        return {"url": self.url.text().strip(), "key": self.key.text().strip(), "dry": self.dry.isChecked()}

    def save_all(self):
        o = self.opt()
        if not o["url"] or not o["key"] or not self.h.whs:
            return self.status.setText("Chưa lưu được: nhập link Apps Script, mã bí mật và đăng nhập WMS trước")
        self.save_local()
        self.save_email()
        kw = {"max": self.max.value(), "shifts": [e.text() for e in self.shifts]}
        if self.board.dirty:
            kw["groups"] = self.board.data()
        self.patch(**kw)
        self.accept()

    def save_local(self):
        settings.save_json("all", "autoswap", {"url": self.url.text().strip(), "key": self.key.text().strip()})

    def save_email(self):
        self.h.cfg["user_email"] = self.h.setting.email.text().strip()
        if self.h.whs:
            settings.save(self.h.whs, self.h.cfg)

    def patch(self, **kw):
        self.send("conf", patch=kw)

    def ticked(self, field, it):
        self.send("toggle", field=field, value=it.data(Qt.UserRole), on=it.checkState() == Qt.Checked)

    def toggled(self, on):
        self.red = set()
        if on:
            return self.beat()
        self.status.setText("Đang tắt")
        self.send("release")

    def send(self, action, **kw):
        self.pending.append((action, kw))
        self.flush()

    def flush(self):
        o, whs = self.opt(), self.h.whs
        if not self.pending or (self.job and self.job.isRunning()):
            return
        if not o["url"] or not o["key"] or not whs:
            self.pending.clear()
            return self.status.setText("Chưa lưu được: nhập link Apps Script, mã bí mật và đăng nhập WMS trước")
        action, kw = self.pending.pop(0)
        email = self.h.cfg.get("user_email") or self.h.session.user_email
        self.start(lambda _p: autoswap.call(o["url"], o["key"], action, whs, email, **kw))

    def start(self, fn):
        self.job = self.Job(fn)
        self.job.done.connect(self.on_done)
        self.job.failed.connect(lambda m: self.status.setText(f"Lỗi, không swap: {m}"))
        self.job.finished.connect(self.flush)
        self.job.start()

    def beat(self):
        h, o = self.h, self.opt()
        if self.whs != h.whs:
            self.whs, self.red, self.conf = h.whs, set(), {}
            self.board.dirty = False
        if not self.switch.isChecked() or not h.whs or (self.job and self.job.isRunning()):
            return
        if not o["url"] or not o["key"]:
            return self.status.setText("Nhập link Apps Script và mã bí mật trước")
        whs, cfg, red = h.whs, h.cfg, self.red
        self.start(lambda p: autoswap.run_cycle(h.session, whs, cfg, o, h.cache.ops, red, p))

    def on_done(self, res):   # không đặt tên 'done': trùng QDialog.done làm nút X bị lỗi
        if "conf" in res and not self.pending:
            self.conf = res["conf"]
            self.max.setValue(self.conf.get("max", 3))
            for e, text in zip(self.shifts, self.conf.get("shifts", [])):
                e.setText(text)
            self.fill()
        if "status" in res and self.switch.isChecked():
            self.status.setText(res["status"])
            self.red = res["red"]
            for line in res["lines"]:
                self.log.appendPlainText(line)

    def fill(self):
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
