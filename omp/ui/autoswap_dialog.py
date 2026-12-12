import os
from datetime import date, datetime

from PySide6.QtCore import QDate, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QTextCharFormat
from PySide6.QtWidgets import (QCalendarWidget, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox, QDoubleSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..core import autoswap, settings
from .group_board import GroupBoard
from .switch import Switch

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
        self.interval = QDoubleSpinBox()
        self.interval.setRange(autoswap.MIN_INTERVAL_MIN, autoswap.MAX_INTERVAL_MIN)
        self.interval.setDecimals(1)
        self.interval.setSingleStep(0.5)
        self.interval.setSuffix(" phút")
        self.interval.editingFinished.connect(lambda: self.patch(interval_min=self.interval.value()))
        host.setting.email.editingFinished.connect(self.save_email)
        form.addRow("Email WMS", host.setting.email)
        form.addRow("Số người tối đa mỗi lượt", self.max)
        form.addRow("Thời gian giữa các lượt cân", self.interval)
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
        info = QLabel(
            "Mặc định mỗi ngày có 2 đợt cân bắt đầu lúc 06:00 và 18:00. "
            "Có thể chỉnh riêng giờ ngày thường và đánh dấu ngày dùng lịch 2 ca khác bên dưới. "
            "App bỏ qua 7 phút 30 giây đầu sau mỗi giờ bắt đầu để WMS cập nhật dữ liệu."
        )
        info.setWordWrap(True)
        lay.addWidget(info)
        self.normal_shifts = QLineEdit(autoswap.DEFAULT_SHIFTS)
        self.edge_shifts = QLineEdit(autoswap.DOUBLE_EDGE_SHIFTS)
        form.addRow("Ngày thường (giờ vào ca)", self.normal_shifts)
        form.addRow("Ngày 2 ca (giờ vào ca)", self.edge_shifts)
        self.normal_shifts.editingFinished.connect(
            lambda: self.patch(normal_shifts=self.normal_shifts.text().strip()))
        self.edge_shifts.editingFinished.connect(
            lambda: self.patch(double_edge_shifts=self.edge_shifts.text().strip()))
        lay.addLayout(form)
        month_row = QHBoxLayout()
        self.month = QComboBox()
        for month in range(1, 13):
            self.month.addItem(f"Tháng {month}", month)
        self.year = QSpinBox()
        self.year.setRange(2000, 2100)
        self.year.setValue(datetime.now().year)
        month_row.addWidget(QLabel("Lịch tháng"))
        month_row.addWidget(self.month)
        month_row.addWidget(self.year)
        month_row.addStretch()
        lay.addLayout(month_row)
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        self.calendar.setFirstDayOfWeek(Qt.Monday)
        self.calendar.setCurrentPage(self.year.value(), self.month.currentData())
        self.calendar.clicked.connect(self.toggle_two_shift_day)
        self.calendar.currentPageChanged.connect(self.calendar_page_changed)
        self.month.currentIndexChanged.connect(self.jump_to_selected_month)
        self.year.valueChanged.connect(self.jump_to_selected_month)
        lay.addWidget(self.calendar)
        self.month_summary = QLabel()
        self.month_summary.setWordWrap(True)
        self.reset_month = QPushButton("Đặt lại tháng này theo lịch ngày đôi mặc định")
        self.reset_month.clicked.connect(self.reset_month_schedule)
        lay.addWidget(self.month_summary)
        lay.addWidget(self.reset_month)
        self._formatted_dates = []
        self.refresh_calendar()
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
        self.interval.setValue(self.conf["interval_min"])
        self.normal_shifts.setText(self.conf["normal_shifts"])
        self.edge_shifts.setText(self.conf["double_edge_shifts"])
        self.refresh_calendar()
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
        kw = {"max": self.max.value(), "interval_min": self.interval.value(),
              "normal_shifts": self.normal_shifts.text().strip(),
              "double_edge_shifts": self.edge_shifts.text().strip()}
        if self.board.dirty:
            kw["groups"] = self.board.data()
            self.board.dirty = False
        self.patch(**kw)
        self.accept()

    def save_email(self):
        self.h.cfg["user_email"] = self.h.setting.email.text().strip()
        if self.h.whs:
            settings.save(self.h.whs, self.h.cfg)

    # ---------- lịch ngày có 2 ca ----------
    def selected_month(self):
        return self.year.value(), int(self.month.currentData())

    def month_dates(self):
        year, month = self.selected_month()
        key = f"{year:04d}-{month:02d}"
        saved = self.conf.get("two_shift_days", {})
        dates = saved.get(key) if key in saved else autoswap.default_two_shift_days(year, month)
        return key, set(dates)

    def jump_to_selected_month(self, *_):
        self.calendar.setCurrentPage(*self.selected_month())

    def calendar_page_changed(self, year, month):
        self.year.blockSignals(True)
        self.year.setValue(year)
        self.year.blockSignals(False)
        self.month.blockSignals(True)
        self.month.setCurrentIndex(month - 1)
        self.month.blockSignals(False)
        self.refresh_calendar()

    def refresh_calendar(self):
        if not hasattr(self, "calendar"):
            return
        for qdate in self._formatted_dates:
            self.calendar.setDateTextFormat(qdate, QTextCharFormat())
        self._formatted_dates.clear()
        key, selected = self.month_dates()
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#FFE08A"))
        fmt.setForeground(QColor("#603D00"))
        fmt.setFontWeight(QFont.Bold)
        for text in selected:
            try:
                d = date.fromisoformat(text)
            except (TypeError, ValueError):
                continue
            if d.year == self.year.value() and d.month == int(self.month.currentData()):
                qdate = QDate(d.year, d.month, d.day)
                self.calendar.setDateTextFormat(qdate, fmt)
                self._formatted_dates.append(qdate)
        days = sorted(date.fromisoformat(x).day for x in selected if self.valid_selected_day(x))
        dates_text = ", ".join(str(d) for d in days) if days else "không có ngày nào"
        self.month_summary.setText(f"Đang tô vàng các ngày 2 ca trong {key}: {dates_text}. Bấm vào ngày để bật/tắt 2 ca.")

    @staticmethod
    def valid_selected_day(text):
        try:
            date.fromisoformat(text)
            return True
        except (TypeError, ValueError):
            return False

    def toggle_two_shift_day(self, qdate):
        key, selected = self.month_dates()
        picked = date(qdate.year(), qdate.month(), qdate.day()).isoformat()
        if picked in selected:
            selected.remove(picked)
        else:
            selected.add(picked)
        monthly = dict(self.conf.get("two_shift_days", {}))
        monthly[key] = sorted(selected)
        self.patch(two_shift_days=monthly)
        self.refresh_calendar()

    def reset_month_schedule(self):
        key, _selected = self.month_dates()
        monthly = dict(self.conf.get("two_shift_days", {}))
        monthly.pop(key, None)
        self.patch(two_shift_days=monthly)
        self.refresh_calendar()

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
            self.state["halted"] = False
            self.state["last_run"] = 0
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
        machine = autoswap.machine_name(cfg, h.session)
        self.job.failed.connect(lambda m, w=whs, machine=machine: self.on_failed(w, machine, m))
        self.job.start()

    def on_done(self, res):   # không đặt tên 'done': trùng QDialog.done làm nút X bị lỗi
        if self.whs == res.get("whs"):
            self.red = res["red"]
            for line in [*res.get("tracking", []), *res["lines"]]:
                self.log.appendPlainText(line)
            self.update_summary()
            if res.get("halted") and self.switch.isChecked():
                self.switch.setChecked(False)
            if self.switch.isChecked():
                self.status.setText(res["status"])
            elif res.get("halted"):
                self.status.setText(res["status"])

    def on_failed(self, whs, machine, message):
        now = datetime.now()
        line = f"{now:%Y-%m-%d %H:%M} — lỗi khi tính toán Auto Swap: {message}"
        autoswap.append_cycle_log(whs, line, machine, now)
        if self.whs == whs:
            self.log.appendPlainText(line)
            self.update_summary()
        if self.switch.isChecked():
            self.status.setText(f"Lỗi, không swap: {message}")

    # ---------- log cục bộ ----------
    def update_summary(self):
        if self.whs:
            n, k = autoswap.summary(self.whs)
            self.summary.setText(f"Hôm nay (kho {self.whs}): {k} lượt chuyển thành công · {n} picker")

    def show_log(self):
        self.log.clear()
        if not self.whs:
            return
        for r in autoswap.read_all_log(self.whs)[-200:]:
            if len(r) >= 6:
                if not r[1]:
                    self.log.appendPlainText(f"{r[0]} — {r[5]}")
                else:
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
