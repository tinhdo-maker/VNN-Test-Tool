"""Hộp thoại "Khung giờ COT" (tab ⚡ COT): sửa giờ COT từng nhà vận chuyển + khung ExHT (lọc thêm theo Cut-off time)."""
import copy

from PySide6.QtCore import QTime
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QTimeEdit, QVBoxLayout, QWidget)

from ..core import cot_report as cr


def _te(hm):
    t = QTimeEdit(QTime.fromString(hm, "HH:mm"))
    t.setDisplayFormat("HH:mm")
    return t


class CotWindowsDialog(QDialog):
    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle("Khung giờ COT")
        self.resize(1100, 640)
        self.rows = []          # (carrier_key, cot_id, widgets...)
        lay = QVBoxLayout(self)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        body = QWidget()
        self.grid = QGridLayout(body)
        sc.setWidget(body)
        lay.addWidget(sc, 1)
        hint = QLabel("ExHT: lọc thêm theo Cut-off time (tick \"Áp dụng\" mới có tác dụng). "
                      "Lệch ngày: ExHT lấy ngày đang chọn cộng thêm số ngày này.")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        foot = QHBoxLayout()
        b_reset = QPushButton("Khôi phục khung giờ mặc định")
        b_reset.clicked.connect(lambda: self._fill(cr.carriers()))
        b_ok, b_no = QPushButton("Lưu"), QPushButton("Đóng")
        b_ok.setObjectName("primary")
        b_ok.clicked.connect(self.accept)
        b_no.clicked.connect(self.reject)
        foot.addWidget(b_reset)
        foot.addStretch()
        foot.addWidget(b_ok)
        foot.addWidget(b_no)
        lay.addLayout(foot)
        self._fill(current)

    def _fill(self, carriers):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.rows = []
        r = 0
        for key, c in carriers.items():
            title = QLabel(c["name"])
            title.setStyleSheet("font-weight:bold;")
            self.grid.addWidget(title, r, 0, 1, 9)
            r += 1
            for cot in c["cots"]:
                name = QLineEdit(cot["name"])
                st, en = _te(cot["start"]), _te(cot["end"])
                xs, xe = _te(cot.get("exht_start", cot["start"])), _te(cot.get("exht_end", cot["end"]))
                off = QComboBox()
                for v, lab in cr.OFFSET_LABELS:
                    off.addItem(lab, v)
                eff = cr.exht_day_offset(key, c, cot)
                off.setCurrentIndex(off.findData("legacy" if eff is None else eff))
                on = QCheckBox("Áp dụng")
                on.setChecked(cot.get("exht_enabled") is True)
                for i, w in enumerate((name, st, en, QLabel("ExHT"), xs, xe, off, on)):
                    self.grid.addWidget(w, r, i)
                self.grid.setColumnStretch(0, 3)
                self.rows.append((key, cot["id"], name, st, en, xs, xe, off, on))
                r += 1
        self.grid.setRowStretch(r, 1)

    def result_windows(self):
        out = {}
        for key, cid, name, st, en, xs, xe, off, on in self.rows:
            out.setdefault(key, []).append({
                "id": cid, "name": name.text().strip() or f"COT {cid}",
                "start": st.time().toString("HH:mm"), "end": en.time().toString("HH:mm"),
                "exht_start": xs.time().toString("HH:mm"), "exht_end": xe.time().toString("HH:mm"),
                "exht_day_offset": off.currentData(), "exht_enabled": on.isChecked()})
        return copy.deepcopy(out)
