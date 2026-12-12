# Outbound Master Picking TEST v1.2.5

Tab **Picker Manager** + **Setting** (chỉ đọc) + panel **Assign** bên phải (nút "Assign ▸") — **phần duy nhất ghi lên WMS**, port từ
Assign Picker Pro v2.3.2 (bỏ Type Setting; "Wave" = nhóm trong Setting: Flow group + Dynamic group + Preferred 3PL).
Có auto-update (updater.py) + build .exe (build_exe.bat / GitHub Actions).

## Assign — lưu ý
Chưa test trên WMS thật: thử 1 nhân viên mỗi Type trước khi gán hàng loạt. Preferred 3PL mặc định là của kho VNN, kho khác phải sửa trong Setting.
Cấu trúc `flow_pick_working_zone_list` khi verify đang đọc theo kiểu "chịu lỗi" (chưa kiểm chứng) — nếu báo LỆCH Flow Pick Zone dù đúng, gửi mình response mẫu.

## Phát hành + auto-update (GitHub)
1. Repo > Settings > Actions > General > Workflow permissions = **Read and write**.
2. Sửa `omp/version.py` (CURRENT_VERSION) + `changelog.txt`, commit, rồi: `git tag vX.Y.Z && git push --tags`.
3. Actions tự build .exe -> publish Release -> ghi version.json (kèm SHA-256) lên main. App đang chạy sẽ hỏi cập nhật khi mở.

## Chạy thử (Windows, đã cài Chrome)
    pip install -r requirements.txt
    python main.py
Chrome do Playwright mở (profile riêng ở %APPDATA%\OutboundMasterPicking\chrome_profile) → đăng nhập WMS, chọn kho.
App tự nhận kho, nạp cài đặt của kho đó và làm mới mỗi 5 phút (nút "Làm mới ngay" để force). **Đừng đóng cửa sổ Chrome đó.**
Không cần `playwright install` vì dùng Chrome đã cài (channel="chrome").

## Lần đầu mỗi kho
Tab Setting → Sync danh sách rule (tự chạy lần đầu) → mỗi nhóm tick Flow group + Dynamic group (hiện tên rule, 1 rule chỉ thuộc 1 nhóm)
→ chỉnh COT / giờ ngừng báo / ngưỡng → Lưu & áp dụng.

## Quy tắc tính
- Dyn = số task `task_status=0`; task nhiều zone ("A2,A3") tính 1 task cho mỗi zone.
- Điểm zone = (Flow/hệ số + Dyn) / Picker. Đỏ = dư người (không đạt ngưỡng), xanh = đạt Flow/Picker ≥ X **hoặc** Dyn/Picker ≥ Y (đổi OR/AND ở Setting).
- Picker: người có hoạt động trong khung giờ tròn hiện tại; gán n zone → mỗi zone tính 1/n. **Picker tính vào nhóm gần nhất**: nhóm có >50% rule (Flow Pick + Dynamic Wave) của picker nằm trong config nhóm đó; Total = hợp các nhóm; không nhóm nào >50% thì bị bỏ + cảnh báo. Nút "Picker thừa rule" chỉ liệt kê rule THỪA so với config nhóm gần nhất; rule thiếu (kể cả picker cố ý gán Only Flow/Only Dynamic) bỏ qua hoàn toàn.
- Zone có việc mà 0 picker → "No Picker": nền trắng, chữ đỏ, ghim đầu, không nằm trong 3 mức xanh/đỏ.
- Bấm vào email trong bảng picker để copy.
- COT: nhóm hiện COT sớm nhất chưa qua giờ ngừng báo (giờ tuyệt đối; nhỏ hơn giờ COT = ngày hôm sau). Pending = `created_count` bảng COT backlog.

## Cần kiểm chứng trên WMS thật
1. Cookie CSRF tên `csrftoken` (giả định như Assign Picker Pro). 2. `production_cut_off_time` = 00:00 ngày COT (theo request mẫu).
3. Ô chọn kho `.whs-select .ssc-select-single-value` (gãy nếu Shopee đổi giao diện). 4. Email người dùng bắt từ request productivity của chính trang WMS; nếu không bắt được → nhập ở Setting.

## Đồng bộ nhiều máy
Tab Setting → **Export cài đặt** (ra file .json) → gửi sang máy khác → **Import cài đặt**. File gồm nhóm, rule, COT, ngưỡng, hệ số, Rule ID, danh sách rule/zone đã Sync; KHÔNG gồm email đăng nhập, email operator, giao diện light/dark (mỗi máy giữ riêng). Import ghi đè cài đặt của kho đang mở (cảnh báo nếu file từ kho khác).

## Auto Swap (chạy cục bộ, không cần Google Sheet)
- Tab Setting → công tắc **Auto Swap** + nút ⚙ (mở cài đặt). Mở app luôn ở trạng thái TẮT.
- **Chỉ bật trên 1 máy cho mỗi kho** (bạn tự điều khiển); mỗi lần gạt bật có hộp xác nhận. Nhãn ở đầu app cho biết trạng thái:
  TẮT / BẬT — chỉ gợi ý / BẬT — máy này đang ghi lên WMS.
- Cài đặt (số người/lượt, ca làm, không swap, nhóm ưu tiên) lưu **trên máy**, theo kho: `%APPDATA%\OutboundMasterPickingTest\autoswap_conf_<kho>.json`.
  Không nằm trong Export/Import cài đặt — máy điều phối tự cài một lần.
- Log: `%APPDATA%\OutboundMasterPickingTest\autoswap_logs\<kho>_<ngày>.csv` (mở bằng Excel). Log lưu cả mọi lần tính toán (kể cả không có picker cần chuyển), gợi ý, lượt bỏ qua và lỗi; mỗi dòng có ngày giờ đầy đủ. Nút "Mở log hôm nay" / "Mở thư mục log" trong cài đặt; có dòng tóm tắt số lượt + số picker trong ngày.
- Chu kỳ Auto Swap chỉnh được trong cài đặt (mặc định 7.5 phút); app bỏ qua 7 phút 30 giây đầu mỗi giờ bắt đầu ca để WMS cập nhật. Mặc định mỗi ngày có 2 đợt lúc 06:00 và 18:00; lịch tháng vẫn cho phép chỉnh riêng ngày dùng lịch 2 ca khác.
- Picker ngoài WHS base được gán theo Flow Pick, giữ Wave Type hiện tại của picker; nếu WMS không trả Wave Type thì dùng mặc định đủ 4 loại như Assign Picker Pro.
- Nếu WMS trả HTTP 403/429, app ghi log và dừng Auto Swap để không tiếp tục gửi request.
- Trước mỗi lần chuyển, app đọc lại zone/rule hiện tại của picker; nếu khác lúc tính toán thì bỏ qua lượt đó.
- Máy bật Auto Swap tắt app/đóng Chrome thì Auto Swap dừng, không máy nào tự tiếp quản.

## Icon
`python scripts/make_icon.py` vẽ lại `assets/icon.ico` + `icon.png` (cần Pillow). Build .exe đã gắn icon (`--icon`) và đóng gói thư mục `assets`.

## Test
    python tests/test_core.py
    python tests/test_autoswap.py
