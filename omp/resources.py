"""Đường dẫn tài nguyên (icon...) chạy được cả khi chạy từ source lẫn khi đã đóng gói .exe (PyInstaller)."""
import sys
from pathlib import Path


def resource_path(rel):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return str(base / rel)
