"""Tab ⚡ COT (port từ IntraCity): tải report Export của WMS cho 1 nhà vận chuyển + 1 khung COT,
gom theo OBVN, loại Cancel, đếm theo trạng thái. Phần ở đây là logic thuần (không dính UI)."""
import copy
import io
import json
import re
import time
import unicodedata
import zipfile
from datetime import datetime, timedelta, timezone

URL_EXPORT = "/api/v2/apps/basic/reportcenter/create_export_task"
URL_EXPORT_LIST = ("/api/v2/apps/basic/reportcenter/search_export_task"
                   "?pageno=1&count=20&export_module=2&task_type=722&is_myself=1")
VN = timezone(timedelta(hours=7))

STATUSES = ["Created", "Pending Pick", "Picking", "Picked", "Pick Fail", "Checking", "Checked", "Pre Sorting",
            "Pre Sorted", "Sorting", "Sorted", "Packing", "Packed", "Shipping", "Outbound", "Cancel"]
CANCEL, OUTBOUND = 15, 14
# Thứ tự nút trạng thái giống IntraCity: None = Tổng
STATUS_BUTTONS = [None, 3, 14, 0, 1, 2, 5, 6, 9, 10, 11, 12, 13]

CARRIERS = {
    "intra": {"name": "Intra City", "channels": ["50057", "50021"], "cots": [
        {"id": "1", "name": "COT 1", "start": "20:00", "end": "23:00"},
        {"id": "2", "name": "COT 2", "start": "23:00", "end": "02:00"},
        {"id": "3", "name": "COT 3", "start": "02:00", "end": "16:00"},
        {"id": "4", "name": "COT 4", "start": "16:00", "end": "20:00"}]},
    "aha": {"name": "AhaMove", "channels": ["50033", "50044"], "cots": [
        {"id": "1", "name": "COT 1", "start": "08:00", "end": "13:00"},
        {"id": "2", "name": "COT 2", "start": "13:00", "end": "18:00"},
        {"id": "3", "name": "COT 3", "start": "18:00", "end": "08:00"}]},
    "sdd": {"name": "SDD", "channels": ["50051"], "cots": [
        {"id": "1", "name": "COT 1", "start": "18:00", "end": "04:00"},
        {"id": "2", "name": "COT 2", "start": "04:00", "end": "09:00"},
        {"id": "3", "name": "COT 3", "start": "09:00", "end": "13:30"},
        {"id": "4", "name": "COT 4", "start": "13:30", "end": "18:00"}]},
    "spxck": {"name": "SPX CK (Cồng kềnh)", "channels": ["50025"], "previous": True, "cots": [
        {"id": "daily", "name": "17H → 17H", "start": "17:00", "end": "17:00"}]},
}


# ExHT: lọc thêm theo Cut-off time. Mặc định tắt; khung ExHT mặc định = khung COT.
for _c in CARRIERS.values():
    for _cot in _c["cots"]:
        _cot.update(exht_start=_cot["start"], exht_end=_cot["end"], exht_enabled=False)

OFFSET_LABELS = [(-1, "Ngày trước (-1)"), (0, "Cùng ngày (0)"), (1, "Ngày sau (+1)"), (2, "Sau 2 ngày (+2)"), ("legacy", "Như cũ")]
_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def carriers(windows=None):
    """Khung giờ COT đang dùng = mặc định + phần người dùng đã sửa trong cài đặt (cfg["cot_windows"])."""
    out = copy.deepcopy(CARRIERS)
    for key, saved in (windows or {}).items():
        if key not in out or not isinstance(saved, list):
            continue
        by_id = {str(c.get("id")): c for c in saved if isinstance(c, dict)}
        for cot in out[key]["cots"]:
            sv = by_id.get(cot["id"])
            if not sv:
                continue
            for f in ("start", "end", "exht_start", "exht_end"):
                if isinstance(sv.get(f), str) and _HM.match(sv[f]):
                    cot[f] = sv[f]
            if isinstance(sv.get("name"), str) and sv["name"].strip():
                cot["name"] = sv["name"].strip()
            if isinstance(sv.get("exht_enabled"), bool):
                cot["exht_enabled"] = sv["exht_enabled"]
            if sv.get("exht_day_offset") in (-1, 0, 1, 2, "legacy") and not isinstance(sv.get("exht_day_offset"), bool):
                cot["exht_day_offset"] = sv["exht_day_offset"]
    return out


def exht_day_offset(key, carrier, cot):
    """Số ngày lệch của khung ExHT so với ngày đang xem; None = "Như cũ" (tính như khung COT của nhà vận chuyển)."""
    v = cot.get("exht_day_offset")
    if isinstance(v, int) and not isinstance(v, bool) and v in (-1, 0, 1, 2):
        return v
    if v == "legacy" or carrier.get("previous"):
        return None
    return 1 if key == "intra" and cot["id"] in ("1", "2") else 0


def exht_range(day, key, carrier, cot):
    """(bắt đầu, kết thúc) theo Cut-off time khi bật "Áp dụng", không bật thì None."""
    if cot.get("exht_enabled") is not True:
        return None
    off = exht_day_offset(key, carrier, cot)
    hours = {"start": cot.get("exht_start", cot["start"]), "end": cot.get("exht_end", cot["end"])}
    if off is None:
        return time_range(day, carrier, hours)
    start_day = (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=off)).strftime("%Y-%m-%d")
    return time_range(start_day, {}, hours)


def time_range(day, carrier, cot):
    """day 'YYYY-MM-DD' -> (bắt đầu, kết thúc) theo Create Time. COT qua đêm (end <= start) cộng 1 ngày ở cuối;
    nhóm 'previous' (SPX CK 17h→17h) lùi đầu 1 ngày."""
    beg = datetime.strptime(day + " " + cot["start"], "%Y-%m-%d %H:%M")
    end = datetime.strptime(day + " " + cot["end"], "%Y-%m-%d %H:%M")
    if carrier.get("previous"):
        return beg - timedelta(days=1), end
    if cot["end"] <= cot["start"]:
        end += timedelta(days=1)
    return beg, end


def export_body(beg, end, channels, exht=None):
    if not channels:
        raise ValueError("Chưa có mã nhà vận chuyển cho nhóm COT.")
    a, b = int(beg.replace(tzinfo=VN).timestamp()), int(end.replace(tzinfo=VN).timestamp())
    extra = dict(beg_ctime=a, end_ctime=b, channel_id_list=list(channels), from_listpage=1, include_sku_list=1,
                 order_type=0, date_ref=0, time_from=a, time_to=b)
    if exht:
        extra.update(beg_cut_off_time=int(exht[0].replace(tzinfo=VN).timestamp()),
                     end_cut_off_time=int(exht[1].replace(tzinfo=VN).timestamp()))
    return dict(export_module=2, task_type=722, extra_data=json.dumps(extra, separators=(",", ":")))


def choose_job(jobs, old_ids, started, task_id):
    """Job export vừa tạo: theo task_id nếu có; không thì job mới (không nằm trong old_ids, ctime >= started-10)."""
    if task_id is not None:
        return next((j for j in jobs if str(j.get("task_id")) == str(task_id)), None)
    fresh = [j for j in jobs if str(j.get("task_id")) not in old_ids
             and float(j.get("ctime") or 0) >= started - 10]
    if len(fresh) > 1:
        raise ValueError("Có nhiều Export cùng lúc; đã dừng để tránh lấy nhầm report.")
    return fresh[0] if fresh else None


def norm(v):
    return unicodedata.normalize("NFC", str(v or "")).strip().lower()


def fold(v):
    """Bỏ dấu để tìm không dấu."""
    s = unicodedata.normalize("NFD", str(v or "").lower().replace("đ", "d"))
    return "".join(c for c in s if not unicodedata.combining(c))


def carrier_match(key, service, state):
    v = norm(service)
    if key == "intra":
        return v in ("spx express", "spx express ndd - trong ngày") and norm(state) in ("hà nội", "thành phố hà nội")
    if key == "aha":
        return v in ("ahamove", "ahamove sbs") or v.startswith(("ahamove -", "ahamove sbs -"))
    if key == "sdd":
        return v == "spx express sbs trong ngày" or v.startswith(("spx express sbs trong ngày -", "spx express sbs - trong ngày"))
    if key == "spxck":
        return v == "spx - hàng cồng kềnh"
    raise ValueError("Không có bộ lọc nhóm " + key)


def status_name(code):
    return STATUSES[code] if isinstance(code, int) and 0 <= code < len(STATUSES) else str(code)


def report_files(data, name=""):
    """Mỗi workbook 1 lần (file .xlsx đơn, hoặc ZIP chứa nhiều .xlsx kể cả trong thư mục con)."""
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ValueError("File tải về không phải XLSX/ZIP.")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if "xl/workbook.xml" in names:
            yield name or "report.xlsx", data
            return
        found = False
        for info in z.infolist():
            fn = info.filename
            base = fn.rsplit("/", 1)[-1]
            if info.is_dir() or fn.startswith("__MACOSX/") or base.startswith(("~$", "._")) or not fn.lower().endswith(".xlsx"):
                continue
            found = True
            yield fn, z.read(info)
        if not found:
            raise ValueError("ZIP không có file XLSX.")


def report_sheets(data):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            try:
                ws.reset_dimensions()      # file export WMS có thể khai báo vùng dữ liệu sai (vd A1) -> đọc thiếu
            except Exception:  # noqa: BLE001
                pass
            yield ws.title, ws.iter_rows(values_only=True)
    finally:
        wb.close()


def parse_report(data, name, key):
    grouped, raw, filtered, files, sheets, diag = {}, 0, 0, 0, 0, []
    required = ["WMS Order No", "Status", "New 3PL"] + (["Buyer State"] if key == "intra" else [])
    for filename, workbook in report_files(data, name):
        files += 1
        try:
            valid = 0
            for sheetname, rows in report_sheets(workbook):
                headers, seen = None, []
                for _ in range(15):
                    r = next(rows, None)
                    if r is None:
                        break
                    if len(seen) < 3:
                        seen.append([str(v).strip() for v in r[:8] if v is not None and str(v).strip()])
                    if any(str(v).strip() == "WMS Order No" for v in r if v is not None):
                        headers = r
                        break
                if headers is None:
                    diag.append(f"{sheetname!r}: {seen}")
                    continue
                idx = {str(v if v is not None else "").strip(): i for i, v in enumerate(headers)}
                for col in required:
                    if col not in idx:
                        raise ValueError(f"Sheet {sheetname}: Report thiếu {col}")
                valid += 1
                sheets += 1
                for row in rows:
                    def get(col, _idx=idx, _row=row):
                        i = _idx.get(col)
                        return _row[i] if i is not None and i < len(_row) and _row[i] is not None else ""
                    ob = str(get("WMS Order No")).strip()
                    if not ob:
                        continue
                    raw += 1
                    if not carrier_match(key, get("New 3PL"), get("Buyer State")):
                        continue
                    filtered += 1
                    if ob not in grouped:
                        status = str(get("Status")).strip()
                        code = next((i for i, s in enumerate(STATUSES) if s.lower() == status.lower()), status)
                        grouped[ob] = dict(order_number=ob, order_status=code, status_text=status,
                                           wave_type=str(get("Wave Type")).strip(), sns=set(), picking=set(),
                                           bsks=set(), sku_names=set(), search_values=set(), area="-",
                                           ctime_text=str(get("Create Time")), cutoff_text=str(get("Cut off Time")))
                    o = grouped[ob]
                    o["search_values"].update(str(v).strip() for v in row if v is not None and str(v).strip())
                    for col, dest in (("Shopee order SN", "sns"), ("Picking ID", "picking"), ("Device ID", "bsks"),
                                      ("Basket ID", "bsks"), ("SKU Name", "sku_names")):
                        v = get(col)
                        if v:
                            o[dest].add(str(v))
            if not valid:
                raise ValueError("Report thiếu WMS Order No hoặc không có sheet dữ liệu đơn. "
                                 + ("Các sheet đọc được (tên + vài dòng đầu): " + " | ".join(diag)[:400] if diag else "File không có sheet nào."))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"{filename}: {exc}") from exc
    orders = [o for o in grouped.values() if o["order_status"] != CANCEL]
    return {"orders": orders, "rawRows": raw, "filteredRows": filtered, "reportFiles": files, "reportSheets": sheets}


def progress(orders):
    done = sum(1 for o in orders if o["order_status"] == OUTBOUND)
    return done, len(orders), (100 * done / len(orders) if orders else 0)


def fetch_report(session, body, progress_cb, poll_sec=3.0, max_polls=60):
    """Tạo Export -> chờ xong -> tải file. Trả (bytes, tên file). Chạy trong thread nền."""
    progress_cb("Đang tạo Export WMS…")
    old = session.request("GET", URL_EXPORT_LIST)
    old_ids = {str(j.get("task_id")) for j in old.get("list") or []}
    started = time.time()
    created = session.request("POST", URL_EXPORT, body)
    task_id = created.get("task_id") or created.get("export_task_id")
    for n in range(max_polls):
        jobs = session.request("GET", URL_EXPORT_LIST).get("list") or []
        job = choose_job(jobs, old_ids, started, task_id)
        if job and int(job.get("task_status") or 0) == 2:
            link = job.get("download_link")
            if not link:
                raise ValueError("Export xong nhưng WMS không trả link tải.")
            progress_cb("Export xong · đang tải file…")
            return session.download(link), job.get("export_file_name") or "report.xlsx"
        pct = (job or {}).get("processed_percentage") or 0
        progress_cb(f"Đang tạo Excel… {pct}%" if job else "Đang chờ WMS…")
        time.sleep(poll_sec)
    raise ValueError("Export quá 3 phút chưa hoàn tất. Đã dừng kiểm tra.")
