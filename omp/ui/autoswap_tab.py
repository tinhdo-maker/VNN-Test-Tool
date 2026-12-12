from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QVBoxLayout, QWidget)

from ..core import autoswap, settings


class AutoSwapTab(QWidget):
    def __init__(self, host, job_cls):
        super().__init__()
        self.h, self.Job, self.job = host, job_cls, None
        self.allow, self.red, self.pending, self.whs = set(), set(), [], None
        lay = QVBoxLayout(self)
        self.on = QCheckBox("Bật Auto Swap Picker")            # không lưu: mở app luôn ở trạng thái tắt
        self.dry = QCheckBox("Chỉ gợi ý (không ghi lên WMS)")
        self.dry.setChecked(True)
        lay.addWidget(self.on)
        lay.addWidget(self.dry)
        saved = settings.load_json("all", "autoswap", {})
        self.fields = {}
        for k, label, dflt in (("url", "Link Apps Script (/exec)", ""), ("key", "Mã bí mật", ""),
                               ("shifts", "Giờ vào ca", "06:00,14:00,22:00")):
            row = QHBoxLayout()
            e = QLineEdit(saved.get(k, dflt))
            if k == "key":
                e.setEchoMode(QLineEdit.Password)
            e.editingFinished.connect(self.save)
            row.addWidget(QLabel(label))
            row.addWidget(e, 1)
            lay.addLayout(row)
            self.fields[k] = e
        self.status = QLabel("Đang tắt")
        self.list = QListWidget()
        self.list.itemChanged.connect(self.ticked)
        self.log = QPlainTextEdit(readOnly=True)
        for w in (self.status, QLabel("Picker được phép swap (chỉ người đang gán 1 zone)"), self.list, self.log):
            lay.addWidget(w)
        self.on.toggled.connect(self.toggled)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.beat)
        self.timer.start(60000)

    def opt(self):
        return dict({k: e.text().strip() for k, e in self.fields.items()}, dry=self.dry.isChecked())

    def save(self):
        settings.save_json("all", "autoswap", {k: e.text().strip() for k, e in self.fields.items()})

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
        if not self.pending or not o["url"] or not whs or (self.job and self.job.isRunning()):
            return
        action, kw = self.pending.pop(0)
        email = self.h.cfg.get("user_email") or self.h.session.user_email
        self.start(lambda _p: autoswap.call(o["url"], o["key"], action, whs, email, **kw))

    def start(self, fn):
        self.job = self.Job(fn)
        self.job.done.connect(self.done)
        self.job.failed.connect(lambda m: self.status.setText(f"Lỗi, không swap: {m}"))
        self.job.finished.connect(self.flush)
        self.job.start()

    def beat(self):
        h, o = self.h, self.opt()
        if self.whs != h.whs:
            self.whs, self.red, self.allow = h.whs, set(), set()
        if not self.on.isChecked() or not h.whs or (self.job and self.job.isRunning()):
            return
        if not o["url"] or not o["key"]:
            return self.status.setText("Nhập link Apps Script và mã bí mật trước")
        whs, cfg, red = h.whs, h.cfg, self.red
        self.start(lambda p: autoswap.run_cycle(h.session, whs, cfg, o, h.cache.ops, red, p))

    def done(self, res):
        if "allow" in res:
            self.allow = set(res["allow"])
            self.show_pickers(self.h.snap)
        if "status" in res and self.on.isChecked():
            self.status.setText(res["status"])
            self.red = res["red"]
            for line in [*res.get("tracking", []), *res["lines"]]:
                self.log.appendPlainText(line)

    def show_pickers(self, snap):
        people = {p["email"]: (p["name"], z) for z, v in (snap or {}).get("pickers", {}).get("total", {}).items()
                  for p in v["list"] if p["n"] == 1}
        self.list.blockSignals(True)
        self.list.clear()
        for em, (name, zone) in sorted(people.items(), key=lambda x: x[1][1]):
            it = QListWidgetItem(f"{zone}  ·  {name}  ·  {em}")
            it.setData(Qt.UserRole, em)
            it.setCheckState(Qt.Checked if em in self.allow else Qt.Unchecked)
            self.list.addItem(it)
        self.list.blockSignals(False)

    def ticked(self, it):
        em, on = it.data(Qt.UserRole), it.checkState() == Qt.Checked
        (self.allow.add if on else self.allow.discard)(em)
        self.send("allow", picker=em, on=on)
