# Một phim, một timeline tổng CapCut PC

Dùng khi người dùng yêu cầu ghép master: các tập nối tiếp theo thứ tự trên **một timeline**, ảnh/thoại/nhạc/phụ đề vẫn là clip native riêng. Draft từng tập là bản trung gian và bản phục hồi. Không render trong bước tạo/ghép master.

## Chọn nguồn và bảo toàn chỉnh sửa

1. Lập manifest danh sách tập và đường dẫn project native cụ thể, chọn phiên bản đã chốt từ báo cáo dựng. Không tự chọn chỉ bằng tên hoặc thời gian sửa file. Đọc `draft_content.json` hiện tại cùng mirror `Timelines`; nếu khác nhau, điều tra trước khi ghép.
2. Snapshot nội dung, metadata và hash trước khi thao tác. Kiểm lại hash trước deploy để không bỏ qua thay đổi phát sinh trong lúc làm. Giữ nguyên project từng tập và các master cũ.
3. Nối theo duration thực tế của timeline đã giãn thoại. Dịch `target_timerange.start` của mọi clip cùng một offset; **không dịch** `source_timerange`, offset keyframe tương đối hoặc thời gian bên trong file WAV. Giữ crop, flip, hiệu ứng, font, âm lượng, trạng thái track và thứ tự layer. Đổi ID nội bộ đồng bộ để tránh va chạm.
4. Giữ các đường dẫn media bền vững. Gói master sao chép và khử trùng ảnh/WAV/font bằng SHA-256; ghi provenance và kiểm hash. Không upload hoặc nhập MP4 phẳng.
5. Ghi `master-ledger.json` và `chapters.csv`: tập, phiên bản nguồn, offset, duration, hash và điểm QA còn mở. Kiểm đủ số clip, phạm vi, phủ hình, đồng bộ thoại/sub, tham chiếu material và modern mirror. Kiểm số học không thay xem/nghe trong CapCut.
6. Tạo project master có tên/phiên bản mới, đăng ký bằng deployer CapCut PC. Ví dụ `Film_MASTER_01-04_v1`. Không ghi đè project đang mở. Chỉ báo đã preview khi thực sự mở và kiểm UI.

## Nối các tập tiếp theo

Đọc **master native đang được người dùng chỉnh sửa** làm phần đầu, chỉ thêm các tập mới chưa có trong sổ. Không tái tạo phần đầu từ các draft tập cũ. Tạo manifest gồm một mục `kind: master` trỏ đến master hiện tại và `ledger` của nó, sau đó là các mục tập mới; cấp tên/đường dẫn output phiên bản mới. Giữ master cũ để phục hồi. Nếu người dùng đã ripple/cắt/dời mốc tập, đối chiếu lại chapter offsets trước khi ghi sổ mới; không tin mốc cũ khi hash master đã đổi. Nếu cấu trúc có compound, group, marker hoặc hiệu ứng chưa hỗ trợ, dừng nhánh ghép tự động để xử lý bảo toàn; không xóa chúng cho qua validator.

Không nối lại tập đã có. Muốn thay bản một tập trong master đã chỉnh sửa phải đánh giá vùng ảnh hưởng và ripple các track cùng nhau; không giả định việc thay tập có duration cũ. Không tự tiếp tục sản xuất các tập đang dừng chỉ vì đang ghép master.

## Công cụ

`scripts/merge_pc_timelines.py` nhận manifest JSON với `name`, `output`, `sources` (mỗi mục có `episode`, `project`; tùy chọn `review`, `kind`, `ledger`). Hỗ trợ track từ workflow DG VEO3 và Z-Image của skill. Dùng `--check-only` để kiểm nguồn offline, rồi `--deploy` để đăng ký qua capcut-mate và compatibility deployer trong `windows-runtime.json`. Chọn tên phù hợp với quy tắc tiền tố của deployer đã cài.

```powershell
$skillDir = Join-Path $env:USERPROFILE '.codex\skills\dich-thuat'
$runtime = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $skillDir 'windows-runtime.json') | ConvertFrom-Json
& $runtime.python -X utf8 (Join-Path $skillDir 'scripts\merge_pc_timelines.py') .\master-input.json --check-only
& $runtime.python -X utf8 (Join-Path $skillDir 'scripts\merge_pc_timelines.py') .\master-input.json --deploy
```

Mục tiêu là **một bản master hiện hành** để chỉnh sửa và render toàn phim một lượt khi người dùng yêu cầu xuất. Các phiên bản lưu trữ không phải nhiều đầu ra cần render riêng.
