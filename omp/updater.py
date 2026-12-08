"""Auto-update kiểu IntraCity: đọc version.json (repo GitHub công khai) -> hỏi -> tải .exe từ Releases -> apply_update.bat."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from .version import CURRENT_VERSION

REPO = "tinhdo-maker/VNN-Test-Tool"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/main/version.json"
ALLOWED_PREFIX = f"https://github.com/{REPO}/releases/download/"
UA = {"User-Agent": "OutboundMasterPicking-Updater", "Cache-Control": "no-cache"}


def parse_version(v):
    """So theo số (tuple), không so chuỗi: '0.10.0' > '0.9.0'."""
    nums = [int(x) for x in re.findall(r"\d+", str(v))[:4]]
    return tuple(nums + [0] * (3 - len(nums)))


def is_newer(remote, local=CURRENT_VERSION):
    return parse_version(remote) > parse_version(local)


class CheckThread(QThread):
    found = Signal(dict)

    def run(self):
        try:   # ?t= để vượt cache vài phút của raw.githubusercontent.com
            req = urllib.request.Request(f"{VERSION_URL}?t={int(time.time())}", headers=UA)
            with urllib.request.urlopen(req, timeout=10) as r:
                info = json.loads(r.read().decode("utf-8"))
            if is_newer(info["version"]) and str(info.get("download_url", "")).startswith(ALLOWED_PREFIX):
                self.found.emit(info)
        except Exception:  # noqa: BLE001  — im lặng: không có mạng/GitHub thì bỏ qua
            pass


class DownloadThread(QThread):
    progress = Signal(int)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, url, sha256=""):
        super().__init__()
        self.url, self.sha = url, (sha256 or "").lower()
        self.cancel = False

    def run(self):
        dest = os.path.join(tempfile.gettempdir(), "OutboundMasterPicking_update.exe")
        try:
            h = hashlib.sha256()
            with urllib.request.urlopen(urllib.request.Request(self.url, headers=UA), timeout=30) as r, open(dest, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                got = 0
                while not self.cancel:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk); h.update(chunk); got += len(chunk)
                    if total:
                        self.progress.emit(int(got * 100 / total))
            if self.cancel:
                return
            if got < 1_000_000:
                raise ValueError("File tải về quá nhỏ — link Release sai?")
            if self.sha and h.hexdigest() != self.sha:
                raise ValueError("Sai mã SHA-256 — file tải về không khớp bản phát hành, đã hủy cập nhật")
            self.done.emit(dest)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


BAT = r'''@echo off
setlocal
set "TARGET=%~1"
set "NEW=%~2"
set /a n=0
:retry
set /a n+=1
timeout /t 1 /nobreak >nul
move /Y "%NEW%" "%TARGET%" >nul 2>&1
if errorlevel 1 (
  if %n% lss 90 goto retry
  exit /b 1
)
start "" "%TARGET%"
(goto) 2>nul & del "%~f0"
'''


def apply_and_restart(new_exe):
    bat = os.path.join(tempfile.gettempdir(), "apply_update.bat")
    with open(bat, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(BAT)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(["cmd", "/c", bat, sys.executable, new_exe], creationflags=flags, close_fds=True)
    QApplication.instance().quit()


def check(parent):
    """Gọi 1 lần khi mở app. Giữ tham chiếu thread trên parent để không bị GC."""
    parent._upd = CheckThread()
    parent._upd.found.connect(lambda info: _ask(parent, info))
    parent._upd.start()


def _ask(parent, info):
    notes = info.get("changelog") or "(không có ghi chú)"
    box = QMessageBox(parent)
    box.setWindowTitle("Có bản cập nhật")
    box.setText(f"Bản mới {info['version']} (đang dùng {CURRENT_VERSION}).\n\n{notes}\n\nCập nhật ngay?")
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    if box.exec() != QMessageBox.Yes:
        return
    if not getattr(sys, "frozen", False):
        QMessageBox.information(parent, "Cập nhật", f"Đang chạy từ mã nguồn — tự tải bản mới ở:\n{info['download_url']}")
        return
    dlg = QProgressDialog("Đang tải bản cập nhật...", "Hủy", 0, 100, parent)
    dlg.setWindowTitle("Cập nhật")
    t = DownloadThread(info["download_url"], info.get("sha256", ""))
    parent._dl = t
    t.progress.connect(dlg.setValue)
    dlg.canceled.connect(lambda: setattr(t, "cancel", True))
    t.failed.connect(lambda m: (dlg.close(), QMessageBox.warning(parent, "Cập nhật lỗi", m)))
    t.done.connect(lambda p: (dlg.close(), apply_and_restart(p)))
    t.start()
    dlg.show()
