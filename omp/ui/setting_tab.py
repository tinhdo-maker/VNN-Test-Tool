import copy
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QHeaderView)

from ..core import settings
from ..core.assign import CHANNEL_NAMES
from .theme import DEFAULT_COLOR, PRESETS
from .multi_dropdown import MultiDropdown

TIME_RE = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")


class SettingTab(QWidget):
    saved = Signal(dict)
    theme_preview = Signal(str, str)       # (sáng/tối, màu chủ đạo) — xem trước ngay trên toàn app
    sync_requested = Signal()
    export_requested = Signal()
    import_requested = Signal()

    def __init__(self):
        super().__init__()
        self.theme_base = ""      # màu chủ đạo đang chọn ("" = mặc định)
        self.cfg, self.cur = settings.default_config(), None
        root = QHBoxLayout(self)

        # ---- cột trái (hẹp, cố định): chung + danh sách nhóm + nút thao tác ----
        self.left_w = QWidget()
        self.left_w.setFixedWidth(340)
        left = QVBoxLayout(self.left_w)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(6)
        root.addWidget(self.left_w)
        gb = QGroupBox("Chung")
        f = QFormLayout(gb)
        f.setVerticalSpacing(4)
        self.factor = QSpinBox(); self.factor.setRange(1, 1000)
        self.mode = QComboBox(); self.mode.addItems(["OR", "AND"])
        self.mode.setToolTip("OR: xanh khi đạt 1 trong 2 ngưỡng. AND: phải đạt cả 2.")
        self.refresh = QSpinBox(); self.refresh.setRange(1, 60); self.refresh.setSuffix(" phút")
        self.ttl = QSpinBox(); self.ttl.setRange(0, 120); self.ttl.setSuffix(" phút")
        self.ttl.setToolTip("Cache zone được gán của picker. 0 = tra lại mỗi lần refresh.")
        self.theme = QComboBox(); self.theme.addItems(["light", "dark"])
        self.theme.currentIndexChanged.connect(self._theme_changed)
        self.email = QLineEdit(); self.email.setPlaceholderText("để trống = tự lấy từ phiên WMS")
        self.rule_id = QLineEdit(); self.rule_id.setToolTip("Assign: Picking Rule ID dùng cho Picker Skill")
        f.addRow("Hệ số Flow (Flow/…)", self.factor)
        f.addRow("Điều kiện xanh", self.mode)
        f.addRow("Tự làm mới mỗi", self.refresh)
        f.addRow("Cache picker skill", self.ttl)
        f.addRow("Giao diện", self.theme)
        cr_ = QHBoxLayout()
        cr_.setSpacing(4)
        for name, hexv in PRESETS:
            b = QPushButton()
            b.setFixedSize(22, 22)
            b.setToolTip(name)
            b.setStyleSheet(f"QPushButton{{background:{hexv};border:2px solid #FFFFFF;border-radius:11px;padding:0;}}"
                            f"QPushButton:hover{{border:2px solid #888;}}")
            b.clicked.connect(lambda _=False, h=hexv: self._set_theme_color(h))
            cr_.addWidget(b)
        b_other = QPushButton("…")
        b_other.setFixedSize(26, 22)
        b_other.setToolTip("Màu khác")
        b_other.clicked.connect(self._pick_theme_color)
        cr_.addWidget(b_other)
        cr_.addStretch()
        f.addRow("Màu chủ đạo", cr_)
        self.swap_row = QHBoxLayout()
        f.addRow("Auto Swap", self.swap_row)
        f.addRow("Picker Skill Rule ID", self.rule_id)
        left.addWidget(gb)

        gl = QGroupBox("Nhóm")
        v = QVBoxLayout(gl)
        self.glist = QListWidget()
        self.glist.currentRowChanged.connect(self._on_row)
        v.addWidget(self.glist)
        v.setSpacing(4)
        h = QHBoxLayout()
        b_add, b_del = QPushButton("Thêm nhóm"), QPushButton("Xóa nhóm")
        b_add.clicked.connect(self._add_group)
        b_del.clicked.connect(self._del_group)
        h.addWidget(b_add); h.addWidget(b_del)
        v.addLayout(h)
        left.addWidget(gl)
        left.addStretch(1)

        b_save = QPushButton("Lưu && áp dụng")
        b_save.setObjectName("primary")
        b_save.clicked.connect(self._save)
        left.addWidget(b_save)

        # ---- cột phải (giãn theo cửa sổ): sửa nhóm ----
        right = QVBoxLayout()
        root.addLayout(right, 1)
        self.box = QGroupBox("Nhóm đang chọn")
        bl = QVBoxLayout(self.box)
        top = QGridLayout()
        top.setHorizontalSpacing(10)
        self.name = QLineEdit()
        self.color_btn = QPushButton("Chọn màu"); self.color_btn.setFixedWidth(110)
        self.color_btn.clicked.connect(self._pick_color)
        self.thr_flow = QDoubleSpinBox(); self.thr_flow.setRange(0, 100000); self.thr_flow.setDecimals(1)
        self.thr_dyn = QDoubleSpinBox(); self.thr_dyn.setRange(0, 100000); self.thr_dyn.setDecimals(2)
        self.channels = MultiDropdown("Chọn preferred 3PL", CHANNEL_NAMES)
        self.channels.setToolTip("Assign: Preferred 3PL khi gán picker vào nhóm này. Được chọn trùng giữa nhiều nhóm.")
        # Sync: 1 dòng chữ in đậm, bấm được, nằm tận cùng bên phải
        self.b_sync = QPushButton("Sync danh sách rule từ WMS")
        self.b_sync.setFlat(True)
        self.b_sync.setCursor(Qt.PointingHandCursor)
        self.b_sync.setToolTip("Lấy lại danh sách rule / zone từ WMS")
        self.b_sync.setStyleSheet("QPushButton{background:transparent;border:none;padding:2px 4px;"
                                  "font-weight:bold;text-decoration:underline;}")
        self.b_sync.clicked.connect(self.sync_requested.emit)
        top.addWidget(QLabel("Tên nhóm"), 0, 0); top.addWidget(self.name, 0, 1)
        top.addWidget(QLabel("Màu"), 0, 2); top.addWidget(self.color_btn, 0, 3)
        top.addWidget(self.b_sync, 0, 4, Qt.AlignRight)
        top.addWidget(QLabel("Xanh khi Flow/Picker ≥"), 1, 0); top.addWidget(self.thr_flow, 1, 1)
        top.addWidget(QLabel("Dyn/Picker ≥"), 1, 2); top.addWidget(self.thr_dyn, 1, 3, 1, 2)
        top.addWidget(QLabel("Preferred 3PL"), 2, 0); top.addWidget(self.channels, 2, 1, 1, 4)
        top.setColumnStretch(1, 1)
        top.setColumnStretch(3, 1)
        bl.addLayout(top)

        lists = QHBoxLayout()
        self.flow_list, self.dyn_list = QListWidget(), QListWidget()
        for title, lw in (("Flow Pick Order Group", self.flow_list), ("Dynamic Wave Order Group", self.dyn_list)):
            lw.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            lw.setTextElideMode(Qt.ElideRight)
            col = QVBoxLayout(); col.addWidget(QLabel(title)); col.addWidget(lw); lists.addLayout(col, 1)
        self.lists_w = QWidget(); self.lists_w.setLayout(lists)
        bl.addWidget(self.lists_w)

        self.cot_box = QWidget()
        cl = QVBoxLayout(self.cot_box); cl.setContentsMargins(0, 0, 0, 0)
        hint = QLabel("Giờ ngừng báo nằm TRƯỚC giờ COT. VD COT 23:59, ngừng 22:35: sau 22:35 báo COT 23:59 ngày mai (D+1). "
                      "Chữ \"trễ\" hiện trong 5 phút cuối trước giờ ngừng.")
        hint.setWordWrap(True)
        hint.setMinimumWidth(0)
        cl.addWidget(hint)
        self.cot_tbl = QTableWidget(0, 2)
        self.cot_tbl.setHorizontalHeaderLabels(["Giờ COT (HH:MM[:SS])", "Ngừng báo lúc (HH:MM)"])
        self.cot_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.cot_tbl.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        cl.addWidget(self.cot_tbl)
        bl.addWidget(self.cot_box)
        bl.addStretch(1)
        right.addWidget(self.box, 1)

        # hàng nút dưới cùng: Thêm/Xóa COT bên trái — Export/Import tận cùng bên phải
        foot = QHBoxLayout()
        self.b_cot_add, self.b_cot_del = QPushButton("Thêm COT"), QPushButton("Xóa COT")
        self.b_cot_add.clicked.connect(lambda: self._cot_row("", ""))
        self.b_cot_del.clicked.connect(self._cot_remove)
        b_exp, b_imp = QPushButton("Export cài đặt"), QPushButton("Import cài đặt")
        b_exp.setToolTip("Xuất toàn bộ cài đặt (nhóm, rule, COT, ngưỡng...) ra file .json để gửi máy khác")
        b_imp.setToolTip("Nạp file cài đặt từ máy khác — ghi đè cài đặt hiện tại của kho này")
        b_exp.clicked.connect(self.export_requested.emit)
        b_imp.clicked.connect(self.import_requested.emit)
        foot.addWidget(self.b_cot_add); foot.addWidget(self.b_cot_del)
        foot.addStretch()
        foot.addWidget(b_exp); foot.addWidget(b_imp)
        right.addLayout(foot)

    # ---------- nạp / ghi ----------
    def set_config(self, cfg):
        self.cfg = copy.deepcopy(cfg)
        self.factor.setValue(self.cfg["factor"])
        self.mode.setCurrentText(self.cfg["mode"])
        self.refresh.setValue(self.cfg["refresh_min"])
        self.ttl.setValue(self.cfg["picker_ttl_min"])
        self.theme.blockSignals(True)
        self.theme.setCurrentText(self.cfg["theme"])
        self.theme.blockSignals(False)
        self.theme_base = self.cfg.get("theme_color") or ""
        self.email.setText(self.cfg["user_email"])
        self.rule_id.setText(self.cfg["picker_skill_rule_id"])
        self.cur = None
        self.glist.blockSignals(True)
        self.glist.clear()
        for g in self.cfg["groups"]:
            self.glist.addItem(g["name"])
        self.glist.blockSignals(False)
        self._fit_glist()
        self.glist.setCurrentRow(0)
        self._load_group(0)

    def _fit_glist(self):
        n = min(max(self.glist.count(), 3), 5)
        rh = self.glist.sizeHintForRow(0) if self.glist.count() else 0
        rh = rh if rh > 0 else 30
        self.glist.setFixedHeight(n * rh + 2 * self.glist.frameWidth() + 6)

    def _on_row(self, row):
        if self.cur is not None and not self._commit():
            self.glist.blockSignals(True); self.glist.setCurrentRow(self.cur); self.glist.blockSignals(False)
            return
        self._load_group(row)

    def _load_group(self, row):
        if row < 0 or row >= len(self.cfg["groups"]):
            self.cur = None
            return
        g = self.cfg["groups"][row]
        self.cur = row
        self.name.setText(g["name"])
        self._set_color(g["color"])
        self.thr_flow.setValue(g["thr_flow"]); self.thr_dyn.setValue(g["thr_dyn"])
        self.channels.set_selected(g.get("channels", []))
        is_total = g["kind"] == "total"
        self.lists_w.setVisible(not is_total); self.cot_box.setVisible(not is_total)
        self.channels.setEnabled(not is_total)
        self.b_cot_add.setVisible(not is_total); self.b_cot_del.setVisible(not is_total)
        self._fill_list(self.flow_list, "flow", "flow_groups", g)
        self._fill_list(self.dyn_list, "dyn", "dyn_groups", g)
        self.cot_tbl.setRowCount(0)
        for c in g["cots"]:
            self._cot_row(c["time"], c["stop"])

    def _fill_list(self, lw, cat_key, field, g):
        """Hiện TÊN rule (không phải mã); rule đã thuộc nhóm khác thì khóa."""
        lw.clear()
        owner = {i: x["name"] for x in self.cfg["groups"] if x is not g for i in x[field]}
        catalog = {c["id"]: c["name"] for c in self.cfg["catalog"][cat_key]}
        for i in g[field]:
            catalog.setdefault(i, i)            # giữ mục "mồ côi" chưa có trong catalog
        for gid, nm in catalog.items():
            it = QListWidgetItem(nm if gid not in owner else f"{nm}  (đã thuộc {owner[gid]})")
            it.setData(Qt.UserRole, gid)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            if gid in owner:
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled)
            it.setCheckState(Qt.Checked if gid in g[field] else Qt.Unchecked)
            it.setToolTip(nm)
            lw.addItem(it)
        self._fit_rows(lw, 5)

    @staticmethod
    def _fit_rows(lw, n):
        """Khung danh sách cao đúng n dòng (còn lại cuộn dọc)."""
        rh = lw.sizeHintForRow(0) if lw.count() else 0
        rh = rh if rh > 0 else 30
        lw.setFixedHeight(n * rh + 2 * lw.frameWidth() + 8)

    def _cot_row(self, t, s):
        r = self.cot_tbl.rowCount()
        self.cot_tbl.insertRow(r)
        self.cot_tbl.setItem(r, 0, QTableWidgetItem(t))
        self.cot_tbl.setItem(r, 1, QTableWidgetItem(s))
        self._fit_cot()

    def _cot_remove(self):
        self.cot_tbl.removeRow(self.cot_tbl.currentRow())
        self._fit_cot()

    def _fit_cot(self):
        """Bảng COT cao vừa đủ số dòng (tối thiểu 2, tối đa 5 dòng — hơn thì cuộn) để không chừa khoảng trống."""
        t = self.cot_tbl
        n = min(max(t.rowCount(), 2), 5)
        rh = t.verticalHeader().defaultSectionSize()
        hh = max(t.horizontalHeader().sizeHint().height(), 28)
        t.setFixedHeight(hh + n * rh + 2 * t.frameWidth() + 6)

    def _set_color(self, c):
        self._color = c
        self.color_btn.setStyleSheet(f"background:{c};color:white;")

    def _pick_color(self):
        c = QColorDialog.getColor(QColor(self._color), self)
        if c.isValid():
            self._set_color(c.name())

    def _checked(self, lw):
        return [lw.item(i).data(Qt.UserRole) for i in range(lw.count()) if lw.item(i).checkState() == Qt.Checked]

    def _commit(self):
        """Ghi widget -> self.cfg['groups'][cur]. False nếu dữ liệu sai."""
        g = self.cfg["groups"][self.cur]
        cots = []
        if g["kind"] != "total":
            for r in range(self.cot_tbl.rowCount()):
                t = (self.cot_tbl.item(r, 0).text() if self.cot_tbl.item(r, 0) else "").strip()
                s = (self.cot_tbl.item(r, 1).text() if self.cot_tbl.item(r, 1) else "").strip()
                if not (TIME_RE.match(t) and TIME_RE.match(s)):
                    QMessageBox.warning(self, "Sai giờ", f"Dòng COT {r + 1}: nhập dạng HH:MM (hoặc HH:MM:SS).")
                    return False
                cots.append({"time": t, "stop": s})
            g["flow_groups"] = self._checked(self.flow_list)
            g["dyn_groups"] = self._checked(self.dyn_list)
            g["cots"] = sorted(cots, key=lambda c: c["time"].zfill(8))
            g["channels"] = self.channels.selected()
        g["name"] = self.name.text().strip() or g["name"]
        g["color"] = self._color
        g["thr_flow"], g["thr_dyn"] = self.thr_flow.value(), self.thr_dyn.value()
        self.glist.item(self.cur).setText(g["name"])
        return True

    def _add_group(self):
        if self.cur is not None and not self._commit():
            return
        n = len(self.cfg["groups"]) + 1
        g = settings._group(f"g{n}_{id(object()) % 9999}", f"Nhóm {n}", "#16A085", [])
        self.cfg["groups"].append(g)
        self.glist.addItem(g["name"])
        self._fit_glist()
        self.glist.setCurrentRow(len(self.cfg["groups"]) - 1)

    def _del_group(self):
        r = self.glist.currentRow()
        if r < 0 or self.cfg["groups"][r]["kind"] == "total":
            QMessageBox.information(self, "Nhóm", "Không xóa được nhóm Total.")
            return
        self.cur = None
        self.cfg["groups"].pop(r)
        self.glist.takeItem(r)
        self._fit_glist()
        self.glist.setCurrentRow(max(0, r - 1))

    # ---------- màu chủ đạo ----------
    def _set_theme_color(self, hexv):
        self.theme_base = "" if hexv.upper() == DEFAULT_COLOR.upper() else hexv.upper()
        self.theme_preview.emit(self.theme.currentText(), self.theme_base)   # đổi ngay trên toàn app; bấm Lưu để giữ

    def _pick_theme_color(self):
        c = QColorDialog.getColor(QColor(self.theme_base or DEFAULT_COLOR), self, "Chọn màu chủ đạo")
        if c.isValid():
            self._set_theme_color(c.name())

    def _theme_changed(self, *_):
        self.theme_preview.emit(self.theme.currentText(), self.theme_base)

    def current_config(self):
        """Cấu hình đang hiển thị trên form (kể cả phần chưa bấm Lưu). None nếu dữ liệu sai."""
        if self.cur is not None and not self._commit():
            return None
        c = self.cfg
        c["factor"], c["mode"], c["refresh_min"] = self.factor.value(), self.mode.currentText(), self.refresh.value()
        c["picker_ttl_min"], c["theme"], c["user_email"] = self.ttl.value(), self.theme.currentText(), self.email.text().strip()
        c["picker_skill_rule_id"] = self.rule_id.text().strip() or "Pick0452"
        c["theme_color"] = self.theme_base
        return copy.deepcopy(c)

    def _save(self):
        c = self.current_config()
        if c is not None:
            self.saved.emit(c)
