"""Tab ⚡ COT (port từ IntraCity): chọn nhà vận chuyển + ngày + khung COT -> Tải dữ liệu từ WMS -> KPI, đếm theo
trạng thái, lọc Wave/tìm kiếm, bảng đơn, Copy OBVN, lưu Excel gốc. Chỉ ĐỌC WMS (tạo Export report của chính user)."""
from PySide6.QtCore import QAbstractTableModel, QDate, QModelIndex, Qt, QThread, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QDateEdit, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QProgressBar, QPushButton, QTableView, QVBoxLayout, QWidget)

from ..core import cot_report as cr

COLS = ["OBVN", "Order SN", "Trạng thái", "Mã rổ / BSK", "Picking ID", "SKU Name", "Create Time", "Cut off Time"]
MAX_ROWS = 5000   # bảng chỉ vẽ tối đa số dòng này (KPI/đếm vẫn tính đủ); Copy OBVN copy đủ danh sách đang lọc


class FetchJob(QThread):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, session, key, body):
        super().__init__()
        self.session, self.key, self.body = session, key, body

    def run(self):
        try:
            data, name = cr.fetch_report(self.session, self.body, self.progress.emit)
            self.progress.emit("Đang đọc Excel và gom theo OBVN…")
            res = cr.parse_report(data, name, self.key)
            res["bytes"], res["name"] = data, name
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class OrdersModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows = []

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows[:MAX_ROWS]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return COLS[section]

    def data(self, index, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        o, c = self.rows[index.row()], index.column()
        return (o["order_number"], ", ".join(sorted(o["sns"])), cr.status_name(o["order_status"]),
                ", ".join(sorted(o["bsks"])), ", ".join(sorted(o["picking"])), ", ".join(sorted(o["sku_names"])),
                o["ctime_text"], o["cutoff_text"])[c]


class StatusButton(QPushButton):
    def __init__(self, label):
        super().__init__()
        self.label = label
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.set_count(0)

    def set_count(self, n):
        self.setText(f"{n:,}\n{self.label}")


class CotTab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.orders, self.report, self.job, self.rng = [], None, None, None
        self.status_sel = None    # None = Tổng
        lay = QVBoxLayout(self)

        body = QHBoxLayout()
        left = QVBoxLayout()
        top = QHBoxLayout()
        self.carrier = QComboBox()
        for k, c in self.carriers().items():
            self.carrier.addItem(c["name"], k)
        self.day = QDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("dd/MM/yyyy")
        self.btn_load = QPushButton("⬇ Tải dữ liệu")
        self.btn_load.setObjectName("primary")
        self.btn_save = QPushButton("Lưu Excel gốc")
        self.btn_save.setEnabled(False)
        self.btn_more = QPushButton("···")
        self.btn_more.setToolTip("Khung giờ COT (sửa giờ COT và ExHT)")
        self.btn_more.setFixedWidth(40)
        self.btn_more.clicked.connect(self.edit_windows)
        for w in (self.carrier, self.day, self.btn_load, self.btn_save, self.btn_more):
            top.addWidget(w)
        top.addStretch()
        left.addLayout(top)

        self.cot_row = QHBoxLayout()
        self.cot_btns, self.cot_id = [], None
        left.addLayout(self.cot_row)
        self.range_lbl = QLabel()
        self.range_lbl.setWordWrap(True)
        left.addWidget(self.range_lbl)

        kpi = QHBoxLayout()
        self.k_total = self._card("TỔNG ĐƠN", "Đơn hợp lệ · đã loại Cancel")
        self.k_out = self._card("ĐƠN OUTBOUND", "Đã hoàn thành Outbound")
        self.k_rate = self._card("TỶ LỆ OUTBOUND", "0 / 0 đơn")
        for k in (self.k_total, self.k_out, self.k_rate):
            kpi.addWidget(k[0], 1)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.k_rate[0].layout().addWidget(self.bar)
        left.addLayout(kpi)
        self.out_lbl = QLabel("Outbound 0 / 0 đơn hợp lệ · đã loại Cancel")
        left.addWidget(self.out_lbl)
        left.addStretch()
        body.addLayout(left, 3)

        gst = QGroupBox("TRẠNG THÁI · BẤM ĐỂ XEM ĐƠN")
        grid = QGridLayout(gst)
        self.sbtn = {}
        for i, code in enumerate(cr.STATUS_BUTTONS):
            b = StatusButton("Tổng" if code is None else cr.STATUSES[code])
            b.clicked.connect(lambda _=False, c=code: self.select_status(c))
            self.sbtn[code] = b
            grid.addWidget(b, i // 4, i % 4)
        body.addWidget(gst, 2)
        lay.addLayout(body)

        flt = QHBoxLayout()
        self.wave = QComboBox()
        self.wave.currentIndexChanged.connect(self.render_table)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Tìm đơn · OBVN, SN, Picking ID, mã rổ… (không cần dấu, nhiều từ phải cùng khớp)")
        self.search.textChanged.connect(self.refresh_view)
        self.btn_copy = QPushButton("Copy OBVN")
        self.count_lbl = QLabel()
        flt.addWidget(QLabel("Wave Type"))
        flt.addWidget(self.wave)
        flt.addWidget(self.search, 1)
        flt.addWidget(self.btn_copy)
        flt.addWidget(self.count_lbl)
        lay.addLayout(flt)

        self.model = OrdersModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        for i, w in enumerate((170, 190, 110, 150, 150, 220, 150)):
            self.table.setColumnWidth(i, w)
        lay.addWidget(self.table, 1)
        self.status = QLabel("Chọn COT và bấm Tải dữ liệu.")
        self.status.setWordWrap(True)          # thông báo lỗi dài không được làm giãn cửa sổ
        lay.addWidget(self.status)

        self.carrier.currentIndexChanged.connect(self.fill_cots)
        self.day.dateChanged.connect(self.update_range)
        self.btn_load.clicked.connect(self.load)
        self.btn_save.clicked.connect(self.save_report)
        self.btn_copy.clicked.connect(self.copy_obvn)
        self.fill_cots()
        self.update_counts([])
        from .theme import get_pal
        self.set_palette(get_pal("light"))

    # ---------- giao diện ----------
    def _card(self, title, caption):
        f = QFrame()
        l = QVBoxLayout(f)
        t, v, c = QLabel(title), QLabel("0"), QLabel(caption)
        t.setStyleSheet("font-weight:bold;")
        v.setStyleSheet("font-size:28px;font-weight:900;")
        l.addWidget(t)
        l.addWidget(v)
        l.addWidget(c)
        return f, v, c

    def set_palette(self, pal):
        """Màu các thẻ KPI + viền mục đang chọn theo bảng màu hiện tại (Setting -> Màu giao diện)."""
        for k, key in ((self.k_total, "kpi1"), (self.k_out, "kpi2"), (self.k_rate, "kpi3")):
            k[0].setStyleSheet(f"QFrame{{background:{pal[key]};border-radius:10px;}} QLabel{{background:transparent;color:white;}}")
        self.setStyleSheet(f"QPushButton:checked{{border:2px solid {pal['sel_border']};font-weight:bold;}}")

    def carriers(self):
        """Khung giờ COT đang dùng: mặc định + phần đã sửa trong cài đặt."""
        return cr.carriers((getattr(self.host, "cfg", None) or {}).get("cot_windows"))

    def carrier_cfg(self):
        return self.carrier.currentData(), self.carriers()[self.carrier.currentData()]

    def reload_windows(self):
        """Cài đặt đổi (đổi kho, import...) -> nạp lại khung giờ COT, giữ COT đang chọn nếu còn."""
        keep = self.cot_id
        self.fill_cots()
        if any(i == keep for i, _ in self.cot_btns):
            self.select_cot(keep)

    def edit_windows(self):
        from .cot_windows_dialog import CotWindowsDialog
        dlg = CotWindowsDialog(self, self.carriers())
        if dlg.exec():
            self.host.save_cot_windows(dlg.result_windows())
            keep = self.cot_id
            self.fill_cots()
            if any(i == keep for i, _ in self.cot_btns):
                self.select_cot(keep)

    def fill_cots(self):
        while self.cot_row.count():
            w = self.cot_row.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.cot_btns = []
        _, c = self.carrier_cfg()
        for cot in c["cots"]:
            if c.get("previous"):
                rng = f"{cot['start']} hôm trước → {cot['end']}"
            else:
                rng = f"{cot['start']}–{cot['end']}" + (" (+1)" if cot["end"] <= cot["start"] else "")
            b = QPushButton(f"{cot['name']}\n{rng}")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, i=cot["id"]: self.select_cot(i))
            self.cot_row.addWidget(b)
            self.cot_btns.append((cot["id"], b))
        self.select_cot(c["cots"][0]["id"])

    def select_cot(self, cid):
        self.cot_id = cid
        for i, b in self.cot_btns:
            b.setChecked(i == cid)
        self.update_range()

    def current_range(self):
        _, c = self.carrier_cfg()
        cot = next(x for x in c["cots"] if x["id"] == self.cot_id)
        return cr.time_range(self.day.date().toString("yyyy-MM-dd"), c, cot)

    def current_exht(self):
        key, c = self.carrier_cfg()
        cot = next(x for x in c["cots"] if x["id"] == self.cot_id)
        return cr.exht_range(self.day.date().toString("yyyy-MM-dd"), key, c, cot)

    def update_range(self):
        beg, end = self.current_range()
        txt = f"{self.carrier.currentText()} · Create Time · {beg:%d/%m/%Y %H:%M} → {end:%d/%m/%Y %H:%M}"
        ex = self.current_exht()
        if ex:
            txt += f" · ExHT {ex[0]:%d/%m/%Y %H:%M} → {ex[1]:%d/%m/%Y %H:%M}"
        self.range_lbl.setText(txt)

    # ---------- tải dữ liệu ----------
    def load(self):
        if self.job and self.job.isRunning():
            return
        s = self.host.session
        if s.state != "ready":
            return self.status.setText("Chưa đăng nhập WMS / chưa chọn kho trong cửa sổ Chrome.")
        key, c = self.carrier_cfg()
        beg, end = self.current_range()
        try:
            body = cr.export_body(beg, end, c["channels"], self.current_exht())
        except ValueError as e:
            return self.status.setText(str(e))
        self.btn_load.setEnabled(False)
        self.rng = (key, beg, end)
        self.job = FetchJob(s, key, body)
        self.job.progress.connect(self.status.setText)
        self.job.done.connect(self.loaded)
        self.job.failed.connect(self.load_failed)
        self.job.start()

    def load_failed(self, msg):
        self.btn_load.setEnabled(True)
        self.status.setText(f"LỖI: {msg}")

    def loaded(self, res):
        self.btn_load.setEnabled(True)
        self.report = (res.pop("bytes"), res.pop("name"))
        self.btn_save.setEnabled(True)
        self.set_orders(res["orders"])
        self.status.setText(f"✓ {self.report[1]} · {res['reportFiles']} file / {res['reportSheets']} sheet · "
                            f"{res['rawRows']} dòng · lọc {res['filteredRows']} dòng · {len(res['orders'])} đơn hợp lệ (đã loại Cancel)")

    def set_orders(self, orders):
        self.orders = orders
        self.wave.blockSignals(True)
        self.wave.clear()
        waves = sorted({o["wave_type"] for o in orders if o["wave_type"]})
        self.wave.addItem(f"Tất cả ({len(orders)})", None)
        for w in waves:
            self.wave.addItem(f"{w} ({sum(1 for o in orders if o['wave_type'] == w)})", w)
        self.wave.blockSignals(False)
        done, total, pct = cr.progress(orders)
        self.k_total[1].setText(f"{total:,}")
        self.k_out[1].setText(f"{done:,}")
        self.k_rate[1].setText(f"{pct:.1f}%")
        self.k_rate[2].setText(f"{done:,} / {total:,} đơn")
        self.out_lbl.setText(f"Outbound {done:,} / {total:,} đơn hợp lệ · đã loại Cancel")
        self.bar.setValue(int(pct))
        self.refresh_view()

    # ---------- lọc ----------
    def base_orders(self):
        """Lọc theo Wave + ô tìm kiếm (chưa lọc trạng thái) — dùng để đếm số trên các nút trạng thái."""
        w = self.wave.currentData()
        toks = cr.fold(self.search.text()).split()
        out = []
        for o in self.orders:
            if w and o["wave_type"] != w:
                continue
            if toks:
                blob = cr.fold(" ".join([o["order_number"], o["status_text"], *o["sns"], *o["picking"], *o["bsks"], *o["sku_names"], *o["search_values"]]))
                if not all(t in blob for t in toks):
                    continue
            out.append(o)
        return out

    def update_counts(self, base):
        cnt = {}
        for o in base:
            cnt[o["order_status"]] = cnt.get(o["order_status"], 0) + 1
        for code, b in self.sbtn.items():
            b.set_count(len(base) if code is None else cnt.get(code, 0))
            b.setChecked(code == self.status_sel)

    def select_status(self, code):
        self.status_sel = code
        self.refresh_view()

    def refresh_view(self, *_):
        self.update_counts(self.base_orders())
        self.render_table()

    def visible_orders(self):
        base = self.base_orders()
        return base if self.status_sel is None else [o for o in base if o["order_status"] == self.status_sel]

    def render_table(self, *_):
        vis = self.visible_orders()
        self.model.set_rows(vis)
        extra = f" (bảng chỉ vẽ {MAX_ROWS:,} dòng đầu)" if len(vis) > MAX_ROWS else ""
        self.count_lbl.setText(f"Hiện {len(vis):,} đơn{extra}")

    # ---------- thao tác ----------
    def copy_obvn(self):
        sel = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        rows = [self.model.rows[i] for i in sel] if sel else self.visible_orders()
        QGuiApplication.clipboard().setText("\n".join(o["order_number"] for o in rows))
        self.status.setText(f"✓ Đã copy {len(rows):,} OBVN")

    def save_report(self):
        if not self.report:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Lưu Excel gốc", self.report[1], "Excel/ZIP (*.xlsx *.zip)")
        if path:
            try:
                with open(path, "wb") as f:
                    f.write(self.report[0])
            except OSError as e:
                QMessageBox.critical(self, "Lưu file", f"Không ghi được file: {e}")
