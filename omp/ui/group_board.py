"""Nhóm zone ưu tiên: thêm/bớt/đặt tên nhóm, kéo thả zone từ danh sách bên dưới."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)


class ZoneList(QListWidget):
    def __init__(self, zones, changed):
        super().__init__()
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setSpacing(3)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.addItems(zones)
        self.changed = changed

    def dropEvent(self, e):
        super().dropEvent(e)
        self.changed()

    def zones(self):
        return [self.item(i).text() for i in range(self.count())]


class GroupBoard(QWidget):
    save = Signal(list)

    def __init__(self):
        super().__init__()
        self.dirty, self.all, self.rows = False, [], []
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Nhóm trên cùng được ưu tiên nhất. Kéo zone từ danh sách dưới vào nhóm."))
        area = QScrollArea()
        area.setWidgetResizable(True)
        box = QWidget()
        self.box = QVBoxLayout(box)
        area.setWidget(box)
        lay.addWidget(area, 3)
        add = QPushButton("+ Thêm nhóm")
        add.clicked.connect(lambda: self.build(self.data() + [{"name": f"Nhóm {len(self.rows) + 1}", "zones": []}], True))
        lay.addWidget(add)
        lay.addWidget(QLabel("Zone chưa vào nhóm"))
        self.pool = ZoneList([], self.touch)
        lay.addWidget(self.pool, 2)
        b = QPushButton("Lưu nhóm")
        b.clicked.connect(lambda: self.save.emit(self.data()))
        lay.addWidget(b)

    def touch(self):
        self.dirty = True

    def data(self):
        return [{"name": name.text(), "zones": lst.zones()} for name, lst in self.rows]

    def load(self, zones, groups):
        if self.dirty and groups != self.data():
            return                      # đang sửa dở: không ghi đè
        self.all = zones
        self.build(groups, False)

    def build(self, groups, dirty):
        self.dirty, self.rows = dirty, []
        while self.box.count():
            w = self.box.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        for i, g in enumerate(groups):
            row = QWidget()
            h = QHBoxLayout(row)
            name = QLineEdit(g["name"])
            name.setFixedWidth(110)
            name.textEdited.connect(lambda _t: self.touch())
            lst = ZoneList(g["zones"], self.touch)
            lst.setMinimumSize(QSize(200, 70))
            rm = QPushButton("✕")
            rm.setFixedWidth(36)
            rm.clicked.connect(lambda _c=False, n=i: self.build([x for j, x in enumerate(self.data()) if j != n], True))
            for w in (name, lst, rm):
                h.addWidget(w)
            self.box.addWidget(row)
            self.rows.append((name, lst))
        self.box.addStretch()
        used = {z for g in groups for z in g["zones"]}
        self.pool.clear()
        self.pool.addItems([z for z in self.all if z not in used])
