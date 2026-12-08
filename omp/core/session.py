"""Một cửa sổ Chrome (Playwright, profile riêng) để người dùng tự đăng nhập WMS + chọn kho.
Mọi request chạy bằng fetch() TRONG trang (dùng phiên đăng nhập có sẵn, không copy cookie).
Playwright sync API chỉ dùng trong 1 thread duy nhất; thread khác gọi qua hàng đợi."""
import json
import queue
import random
import threading
import time
from concurrent.futures import Future

BASE = "https://wms.ssc.shopee.vn"

JS_FETCH = """async ({url, method, body, headers}) => {
  const r = await fetch(url, {method, credentials: 'include', headers,
                              body: body ? JSON.stringify(body) : undefined});
  return {status: r.status, text: await r.text()};
}"""
# Giống content.js của Assign Picker Pro: ô chọn kho hiển thị dạng "VN - VNN"
JS_WHS = """() => { const el = document.querySelector('.whs-select .ssc-select-single-value');
                   return el ? el.innerText.trim() : ''; }"""


JS_DOWNLOAD = """async ({url}) => {
  const ctrl = new AbortController(); const timer = setTimeout(() => ctrl.abort(), 90000);
  try {
    const r = await fetch(url, {method: 'GET', credentials: 'include', signal: ctrl.signal});
    if (!r.ok) return {status: r.status, data: ''};
    const bytes = new Uint8Array(await r.arrayBuffer()); let text = '';
    for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
    return {status: r.status, data: btoa(text)};
  } finally { clearTimeout(timer); }
}"""


class WmsError(Exception):
    pass


class RateLimited(WmsError):
    pass


class WmsSession(threading.Thread):
    GAP = 0.35      # giãn nhịp giống Assign Picker Pro (chống crawler TSS)
    JITTER = 0.25

    def __init__(self, profile_dir):
        super().__init__(daemon=True)
        self.profile_dir = profile_dir
        self.q = queue.Queue()
        self.whs = None
        self.user_email = ""
        self.state = "starting"      # starting | login | need_whs | ready | closed
        self.error = ""
        self._last = 0.0
        self._stop = False
        self.ctx = self.page = None

    # ---------- thread Playwright ----------
    def run(self):
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                self.ctx = p.chromium.launch_persistent_context(
                    str(self.profile_dir), channel="chrome", headless=False, no_viewport=True)
                self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
                self.page.on("request", self._sniff)
                self.page.goto(BASE, wait_until="domcontentloaded")
                self.state = "login"
                next_probe = 0.0
                while not self._stop:
                    try:
                        job = self.q.get_nowait()
                    except queue.Empty:
                        job = None
                    if job:
                        self._do(*job)
                    else:
                        if time.time() >= next_probe:
                            self._probe()
                            next_probe = time.time() + 2
                        self.page.wait_for_timeout(150)   # ném lỗi khi cửa sổ bị đóng
        except Exception as e:  # noqa: BLE001
            self.error = f"{type(e).__name__}: {e}"
        finally:
            self.state = "closed"
            while True:
                try:
                    fut = self.q.get_nowait()[0]
                except queue.Empty:
                    break
                if not fut.done():
                    fut.set_exception(WmsError("Cửa sổ Chrome đã đóng"))

    def _sniff(self, req):
        """Bắt email người đăng nhập từ chính request mà trang WMS tự gửi."""
        try:
            if "productivity_info" in req.url and req.post_data:
                em = json.loads(req.post_data).get("user_email")
                if em:
                    self.user_email = em
        except Exception:  # noqa: BLE001
            pass

    def _probe(self):
        try:
            if not self.page.url.startswith(BASE):
                self.state = "login"
                return
            t = self.page.evaluate(JS_WHS)
            parts = [x.strip() for x in t.split("-")] if t else []
            self.whs = (parts[-1] if len(parts) > 1 else t) or None
            self.state = "ready" if self.whs else "need_whs"
        except Exception:  # noqa: BLE001  (đang điều hướng...)
            pass

    def _do(self, fut, method, path, body):
        if method == "WINDOW":
            try:
                from . import winhide
                if body:
                    self._hidden = winhide.hide(self.page)
                else:
                    winhide.show(getattr(self, "_hidden", []))
                return fut.set_result(True)
            except Exception as e:  # noqa: BLE001
                return fut.set_exception(e)
        if method == "DOWNLOAD":
            return self._download(fut, path)
        try:
            wait = self._last + self.GAP + random.random() * self.JITTER - time.time()
            if wait > 0:
                self.page.wait_for_timeout(int(wait * 1000))
            if not self.page.url.startswith(BASE):
                raise WmsError("Chưa ở trang WMS — hãy đăng nhập trong cửa sổ Chrome")
            headers = {"accept": "application/json, text/plain, */*", "x-cctv-tenant-id": "WMS"}
            for c in self.ctx.cookies(BASE):          # tên cookie csrftoken là giả định (như Assign Picker Pro)
                if c["name"] == "csrftoken":
                    headers["x-csrftoken"] = c["value"]
            if method == "POST":
                headers["content-type"] = "application/json;charset=UTF-8"
            res = self.page.evaluate(JS_FETCH, {"url": BASE + path, "method": method,
                                                "body": body, "headers": headers})
            self._last = time.time()
            if res["status"] in (403, 429):
                raise RateLimited(f"HTTP {res['status']} — có thể bị chặn bởi cơ chế chống crawler, đã dừng, không tự gọi lại")
            try:
                obj = json.loads(res["text"])
            except ValueError:
                raise WmsError("Phản hồi không phải JSON — kiểm tra đăng nhập WMS")
            if obj.get("retcode") != 0:
                raise WmsError(f"{path.split('/')[-1]}: {obj.get('message') or obj.get('retcode')}")
            fut.set_result(obj.get("data") or {})
        except Exception as e:  # noqa: BLE001
            fut.set_exception(e)

    def _download(self, fut, url):
        """Tải file nhị phân (report Export) bằng phiên đăng nhập trong trang. Chỉ nhận link /oss_downloads_v2/ của WMS."""
        import base64
        from urllib.parse import urlsplit
        try:
            u = urlsplit(url if url.startswith("http") else BASE + url)
            if f"{u.scheme}://{u.netloc}" != BASE or not u.path.startswith("/oss_downloads_v2/"):
                raise WmsError("Link tải không phải report WMS.")
            wait = self._last + self.GAP + random.random() * self.JITTER - time.time()
            if wait > 0:
                self.page.wait_for_timeout(int(wait * 1000))
            res = self.page.evaluate(JS_DOWNLOAD, {"url": u.geturl()})
            self._last = time.time()
            if res["status"] in (403, 429):
                raise RateLimited(f"HTTP {res['status']} khi tải report — đã dừng, không tự gọi lại")
            if res["status"] != 200 or not res["data"]:
                raise WmsError(f"Tải report thất bại (HTTP {res['status']})")
            fut.set_result(base64.b64decode(res["data"]))
        except Exception as e:  # noqa: BLE001
            fut.set_exception(e)

    # ---------- gọi từ thread khác ----------
    def request(self, method, path, body=None, timeout=90):
        if self.state == "closed":
            raise WmsError("Cửa sổ Chrome đã đóng — khởi động lại app")
        fut = Future()
        self.q.put((fut, method, path, body))
        return fut.result(timeout)

    def download(self, url, timeout=180):
        if self.state == "closed":
            raise WmsError("Cửa sổ Chrome đã đóng — khởi động lại app")
        fut = Future()
        self.q.put((fut, "DOWNLOAD", url, None))
        return fut.result(timeout)

    def stop(self):
        self._stop = True
