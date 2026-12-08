"""Ô chọn nhiều dạng drop-down có tên (kiểu Assign Picker Pro): bấm mở bảng, tick, "Chọn tất cả / Bỏ chọn hết", "Áp dụng"."""
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)


class _Popup(QFrame):
    applied = Signal(list)

    def __init__(self, parent):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("msddPopup")
        self.setStyleSheet("#msddPopup{border:2px solid #EE4D2D;border-radius:10px;}")
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-weight:bold;")
        self.badge = QLabel()
        self.badge.setStyleSheet("background:#EE4D2D;color:white;border-radius:9px;padding:1px 10px;font-weight:bold;")
        head.addWidget(self.title, 1)
        head.addWidget(self.badge)
        lay.addLayout(head)
        row = QHBoxLayout()
        b_all, b_none = QPushButton("Chọn tất cả"), QPushButton("Bỏ chọn hết")
        b_all.clicked.connect(lambda: self._set_all(Qt.Checked))
        b_none.clicked.connect(lambda: self._set_all(Qt.Unchecked))
        row.addWidget(b_all)
        row.addWidget(b_none)
        lay.addLayout(row)
        self.lw = QListWidget()
        self.lw.itemChanged.connect(self._count)
        lay.addWidget(self.lw, 1)
        ok = QPushButton("Áp dụng")
        ok.setObjectName("primary")
        ok.clicked.connect(self._apply)
        lay.addWidget(ok)

    def load(self, title, options, selected):
        self.title.setText(title)
        self.lw.blockSignals(True)
        self.lw.clear()
        for oid, name in options.items():
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, oid)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if oid in selected else Qt.Unchecked)
            self.lw.addItem(it)
        self.lw.blockSignals(False)
        self._count()

    def _set_all(self, st):
        self.lw.blockSignals(True)
        for i in range(self.lw.count()):
            self.lw.item(i).setCheckState(st)
        self.lw.blockSignals(False)
        self._count()

    def _checked(self):
        return [self.lw.item(i).data(Qt.UserRole) for i in range(self.lw.count()) if self.lw.item(i).checkState() == Qt.Checked]

    def _count(self, *_):
        self.badge.setText(f"{len(self._checked())} đã chọn")

    def _apply(self):
        self.applied.emit(self._checked())
        self.hide()


class MultiDropdown(QPushButton):
    """Chọn nhiều mục theo TÊN, lưu theo mã. Cho phép trùng giữa các nhóm (không khóa như rule)."""
    changed = Signal(list)

    def __init__(self, title="Chọn", options=None):
        super().__init__()
        self.title, self.options, self._sel = title, dict(options or {}), []
        self.setStyleSheet("text-align:left;padding:6px 10px;")
        self.setCursor(Qt.PointingHandCursor)
        self.popup = _Popup(self)
        self.popup.setMinimumWidth(360)
        self.popup.applied.connect(self._applied)
        self.clicked.connect(self._open)
        self._refresh_text()

    def set_options(self, options):
        self.options = dict(options)
        self._refresh_text()

    def set_selected(self, ids):
        self._sel = [str(i) for i in ids]
        self._refresh_text()

    def selected(self):
        return list(self._sel)

    def _all_options(self):
        opts = dict(self.options)
        for i in self._sel:
            opts.setdefault(i, i)          # mã chưa có tên (kho khác) vẫn giữ nguyên
        return opts

    def _refresh_text(self):
        names = [self._all_options().get(i, i) for i in self._sel]
        tip = "\n".join(names)
        self.setToolTip(tip)
        self.setText(f"{self.title}   ·   {len(self._sel)} đã chọn  ▾")

    def _open(self):
        self.popup.load(self.title, self._all_options(), set(self._sel))
        self.popup.resize(max(self.width(), 360), 360)
        self.popup.move(self.mapToGlobal(QPoint(0, self.height())))
        self.popup.show()

    def _applied(self, ids):
        order = list(self._all_options())
        self._sel = [i for i in order if i in ids]
        self._refresh_text()
        self.changed.emit(self.selected())
