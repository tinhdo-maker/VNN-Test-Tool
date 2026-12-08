"""Ẩn/hiện hẳn cửa sổ Chrome của app (mất khỏi taskbar). Chỉ Windows."""
import ctypes
from ctypes import wintypes

MARK = "OMP-CHROME-MARK"


def _windows():
    u = ctypes.windll.user32
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _l):
        title, pid = ctypes.create_unicode_buffer(512), wintypes.DWORD()
        u.GetWindowTextW(h, title, 512)
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        out.append((h, pid.value, title.value, bool(u.IsWindowVisible(h))))
        return True

    u.EnumWindows(cb, 0)
    return out


def hide(page):
    """Đánh dấu tiêu đề để tìm đúng Chrome của app (không đụng Chrome cá nhân). Trả danh sách cửa sổ đã ẩn."""
    old = page.title()
    page.evaluate("t => document.title = t", MARK)
    page.wait_for_timeout(700)
    wins = _windows()
    page.evaluate("t => document.title = t", old)
    pids = {pid for _h, pid, title, _v in wins if MARK in title}
    hidden = [h for h, pid, title, visible in wins if pid in pids and visible and title]
    for h in hidden:
        ctypes.windll.user32.ShowWindow(h, 0)
    if not hidden:
        raise RuntimeError("Không tìm thấy cửa sổ Chrome (để tab WMS đang mở trước mặt rồi thử lại)")
    return hidden


def show(handles):
    for h in handles:
        ctypes.windll.user32.ShowWindow(h, 5)
