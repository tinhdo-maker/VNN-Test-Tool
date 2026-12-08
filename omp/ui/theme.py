# Tông xanh Man City: sáng = xanh-trắng, tối = xanh-đen
import hashlib
import re
import tempfile
from pathlib import Path

PAL = {
    "light": dict(bg="#F3F7FC", panel="#FFFFFF", text="#10243E", sub="#5B6B80", primary="#6CABDD",
                  navy="#1C2C5B", border="#D5E2F0", accent="#2F7FC1",
                  green_border="#1B8E3E", green_bg=["#E6F7EA", "#C9EDD4"],
                  red_border="#C62828", red_bg=["#FDEDED", "#F9D2D2", "#F3B3B3"],
                  sel_border="#EE4D2D", sel_bg="#FFF5F2", box="#7F93AB", box_off="#BFCBDA",
                  cta="#EE4D2D", kpi1="#2454BB", kpi2="#087F83", kpi3="#8928BD", on_primary="#FFFFFF"),
    "dark": dict(bg="#0A1424", panel="#101F36", text="#E6EEF8", sub="#8FA3BD", primary="#6CABDD",
                 navy="#1C2C5B", border="#1F3556", accent="#6CABDD",
                 green_border="#3DBE62", green_bg=["#12301F", "#17432A"],
                 red_border="#EF5350", red_bg=["#3A1B1E", "#4E1F23", "#672529"],
                 sel_border="#EE4D2D", sel_bg="#3A1B1E", box="#8FA3BD", box_off="#3A506F",
                 cta="#EE4D2D", kpi1="#2454BB", kpi2="#087F83", kpi3="#8928BD", on_primary="#FFFFFF"),
}


HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_COLOR = PAL["light"]["primary"]      # xanh biển mặc định
# Màu chủ đạo chọn nhanh: (tên, mã). Mã đầu tiên = mặc định.
PRESETS = [("Xanh biển (mặc định)", DEFAULT_COLOR), ("Xanh lá", "#2E9E6B"), ("Cam", "#F28C28"),
           ("Hồng", "#E0578F"), ("Tím", "#8B5CF6"), ("Đỏ", "#D64545"), ("Xám", "#6B7C93")]


def get_pal(theme, base=None):
    """Bảng màu sáng/tối. `base` = màu chủ đạo người dùng chọn (#RRGGBB); không chọn / chọn màu mặc định thì giữ nguyên
    bảng màu gốc, chọn màu khác thì nền, viền, chữ, nút... đều suy ra từ màu đó."""
    pal = {k: (list(v) if isinstance(v, list) else v) for k, v in PAL.get(theme, PAL["light"]).items()}
    if not (isinstance(base, str) and HEX_RE.match(base)) or base.upper() == DEFAULT_COLOR.upper():
        return pal
    base = base.upper()
    W, K = "#FFFFFF", "#000000"
    lum = lambda c: 0.299 * int(c[1:3], 16) + 0.587 * int(c[3:5], 16) + 0.114 * int(c[5:7], 16)
    pal["primary"] = base
    pal["on_primary"] = "#10243E" if lum(base) > 170 else "#FFFFFF"      # chữ trên nút: màu sáng thì dùng chữ tối
    pal["navy"] = _mix(base, K, .45)
    pal["kpi1"] = _mix(base, K, .30)
    if theme == "dark":
        pal.update(bg=_mix(base, K, .90), panel=_mix(base, K, .82), border=_mix(base, K, .62), text=_mix(base, W, .90),
                   sub=_mix(base, W, .45), accent=base, box=_mix(base, W, .45), box_off=_mix(base, K, .55))
    else:
        pal.update(bg=_mix(base, W, .93), panel=W, border=_mix(base, W, .70), text=_mix(base, K, .84),
                   sub=_mix(_mix(base, K, .84), W, .42), accent=_mix(base, K, .22), box=_mix(base, K, .10),
                   box_off=_mix(base, W, .60))
    return pal


def _mix(a, b, t):
    """Trộn màu a với b theo tỉ lệ t (0 = a, 1 = b)."""
    pa, pb = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(pa, pb))


def _icon_dir():
    try:
        from ..core.settings import APP_DIR
        d = APP_DIR / "icons"
        d.mkdir(parents=True, exist_ok=True)
        return d
    except Exception:  # noqa: BLE001
        d = Path(tempfile.gettempdir()) / "omp_icons"
        d.mkdir(parents=True, exist_ok=True)
        return d


def make_indicators(theme, pal=None):
    """Vẽ ô tick / nút radio bằng QPainter (cần QApplication đã tạo). Trả dict tên -> đường dẫn.
    Lý do: khi QSS đã set nền cho QWidget thì ô tick mặc định của Qt biến mất (nhất là nền sáng)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
    p, d, out = pal or PAL[theme], _icon_dir(), {}
    tag = hashlib.md5("|".join(p[k] for k in ("box", "box_off", "panel", "accent")).encode()).hexdigest()[:6]
    S = 18

    def canvas():
        pm = QPixmap(S, S)
        pm.fill(Qt.transparent)
        g = QPainter(pm)
        g.setRenderHint(QPainter.Antialiasing)
        return pm, g

    def save(name, pm):
        path = d / f"{theme}_{tag}_{name}.png"
        pm.save(str(path), "PNG")
        out[name] = path.as_posix()

    for disabled in (False, True):
        sfx = "_dis" if disabled else ""
        edge = QColor(p["box_off"] if disabled else p["box"])
        fill = QColor(p["panel"])
        acc = QColor(p["box_off"] if disabled else p["accent"])
        # ô vuông chưa tick
        pm, g = canvas()
        g.setPen(QPen(edge, 1.6)); g.setBrush(fill)
        g.drawRoundedRect(QRectF(1.5, 1.5, S - 3, S - 3), 4, 4); g.end()
        save("box_off" + sfx, pm)
        # ô vuông đã tick (nền đặc + dấu ✓ trắng)
        pm, g = canvas()
        g.setPen(QPen(acc, 1.6)); g.setBrush(acc)
        g.drawRoundedRect(QRectF(1.5, 1.5, S - 3, S - 3), 4, 4)
        g.setPen(QPen(QColor("white"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        g.drawPolyline([QPointF(4.8, 9.4), QPointF(7.9, 12.5), QPointF(13.4, 5.8)]); g.end()
        save("box_on" + sfx, pm)
        # radio chưa chọn / đã chọn
        pm, g = canvas()
        g.setPen(QPen(edge, 1.6)); g.setBrush(fill)
        g.drawEllipse(QRectF(1.5, 1.5, S - 3, S - 3)); g.end()
        save("radio_off" + sfx, pm)
        pm, g = canvas()
        g.setPen(QPen(acc, 1.8)); g.setBrush(fill)
        g.drawEllipse(QRectF(1.5, 1.5, S - 3, S - 3))
        g.setPen(Qt.NoPen); g.setBrush(acc)
        g.drawEllipse(QRectF(5.2, 5.2, S - 10.4, S - 10.4)); g.end()
        save("radio_on" + sfx, pm)
    return out


def qss(theme, base=None):
    p = get_pal(theme, base)
    try:
        ic = make_indicators(theme, p)
    except Exception:  # noqa: BLE001  (không có QApplication / không ghi được file -> dùng ô mặc định)
        ic = None
    ind = ""
    if ic:
        ind = f"""
QCheckBox::indicator, QListView::indicator, QTableView::indicator, QRadioButton::indicator {{ width: 18px; height: 18px; }}
QCheckBox::indicator:unchecked, QListView::indicator:unchecked, QTableView::indicator:unchecked {{ image: url("{ic['box_off']}"); }}
QCheckBox::indicator:checked, QListView::indicator:checked, QTableView::indicator:checked {{ image: url("{ic['box_on']}"); }}
QCheckBox::indicator:unchecked:disabled, QListView::indicator:unchecked:disabled {{ image: url("{ic['box_off_dis']}"); }}
QCheckBox::indicator:checked:disabled, QListView::indicator:checked:disabled {{ image: url("{ic['box_on_dis']}"); }}
QRadioButton::indicator:unchecked {{ image: url("{ic['radio_off']}"); }}
QRadioButton::indicator:checked {{ image: url("{ic['radio_on']}"); }}
"""
    return f"""
QWidget {{ background: {p['bg']}; color: {p['text']}; font-size: 13px; }}
QTabWidget::pane {{ border: 1px solid {p['border']}; border-radius: 8px; }}
QTabBar::tab {{ background: {p['panel']}; padding: 8px 18px; border: 1px solid {p['border']};
               border-top-left-radius: 8px; border-top-right-radius: 8px; margin-right: 2px; }}
QTabBar::tab:selected {{ background: {p['primary']}; color: {p['on_primary']}; font-weight: bold; }}
QPushButton {{ background: {p['primary']}; color: {p['on_primary']}; border: none; border-radius: 6px; padding: 6px 14px; font-weight: bold; }}
QPushButton:hover {{ background: {p['navy']}; }}
QPushButton:disabled {{ background: {p['border']}; color: {p['sub']}; }}
QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {p['cta']}, stop:1 {_mix(p['cta'], '#FFFFFF', .18)});
                      border-radius: 8px; padding: 10px; font-size: 14px; }}
QPushButton#primary:hover {{ background: {_mix(p['cta'], '#000000', .15)}; }}
QPushButton#primary:disabled {{ background: {_mix(p['cta'], p['bg'], .65)}; color: white; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QTableWidget, QPlainTextEdit, QTextEdit {{
    background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 6px; padding: 3px; }}
QPlainTextEdit:focus, QLineEdit:focus {{ border: 1.5px solid {p['sel_border']}; }}
QHeaderView::section {{ background: {p['panel']}; border: none; padding: 4px; font-weight: bold; }}
QGroupBox {{ border: 1px solid {p['border']}; border-radius: 8px; margin-top: 12px; padding-top: 10px; font-weight: bold; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {p['primary']}; }}
QScrollArea {{ border: none; }}
QRadioButton#optcard {{ background: {p['panel']}; border: 1.5px solid {p['border']}; border-radius: 8px;
                       padding: 8px 10px; spacing: 8px; font-weight: 600; }}
QRadioButton#optcard:checked {{ background: {p['sel_bg']}; border: 1.5px solid {p['sel_border']}; }}
QLabel#fieldlabel {{ font-weight: bold; background: transparent; }}
{ind}"""
