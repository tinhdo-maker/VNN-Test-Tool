from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QCheckBox


class Switch(QCheckBox):
    """Công tắc kiểu iPhone: xanh lá = bật, xám = tắt."""
    def __init__(self):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(QSize(51, 31))

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#34C759" if self.isChecked() else "#C7C7CC"))
        p.drawRoundedRect(QRectF(0, 0, 51, 31), 15.5, 15.5)
        x = 22 if self.isChecked() else 2
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(x, 3, 27, 27))
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(x, 2, 27, 27))
