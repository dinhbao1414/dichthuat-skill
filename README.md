# dich-thuat

Skill Codex cho dịch thuật, chuyển thể phụ đề Trung → Nhật, thoại VOICEVOX Nhật, phụ đề Nhật–Việt và dựng timeline CapCut PC từ ảnh Muse2API hoặc pipeline ảnh local.

## Quy tắc đầu ra

- Mặc định tạo timeline chỉnh sửa được trên CapCut PC; chỉ render khi người dùng yêu cầu rõ ràng.
- Mỗi tập có draft riêng. Ghép timeline tổng khi được yêu cầu. Giữ hình, thoại, nhạc và phụ đề trên các clip/track riêng.
- Tự tạo nhạc nền MusicVAE trên CPU khi máy có đủ thành phần. Có thể chọn bắt buộc tạo nhạc hoặc dựng bản thoại.
- Bỏ thẻ cuối tập “Còn tiếp / つづく / 未完待续”, bảo toàn câu thoại cuối và ripple đồng bộ mọi track. Giữ kết phim.
- Giữ master cũ và các chỉnh sửa native; kiểm nguồn, media, timecode và giao diện trước khi bàn giao.

Hướng dẫn chính: [SKILL.md](SKILL.md). Cài đặt nhanh trên máy mới (1-lệnh cho AI): [SETUP_NEW_MACHINE_AI.md](SETUP_NEW_MACHINE_AI.md). Quy trình mặc định: [dựng phim nhanh](references/dung-phim-nhanh.md) (`ingest_source.py` rồi `make_series.py`). Chi tiết từng bước và nhánh cũ: [quy tắc đầy đủ](references/dung-phim-chi-tiet.md), [dựng ảnh Muse2API](references/dg-veo3-capcut.md), [timeline local](references/capcut-pc-timeline.md), [master](references/capcut-pc-master.md), [MusicVAE](references/musicvae-capcut.md).

## Cài skill

Trên máy chưa có thư mục skill:

```powershell
git clone https://github.com/Hoangmanhchinhmmo/dich-thuat-skill.git "$env:USERPROFILE\.codex\skills\dich-thuat"
```

Repo riêng tư cần quyền truy cập tài khoản GitHub. Nếu thư mục đã tồn tại, sao lưu/đối chiếu trước; không chép đè cấu hình hoặc thay đổi local.

Để dùng các script phim, sao chép `windows-runtime.example.json` thành `windows-runtime.json` rồi thay bằng đường dẫn thật. Tệp ví dụ không tự cài runtime và không tự mở rộng biến môi trường. `windows-runtime.json` được Git bỏ qua để giữ cấu hình riêng từng máy.

Nhánh dựng ảnh dùng **SurfProxyManager** (`./SurfProxyManager`) + **Muse2API** (`./muse2api`, khởi động chung bằng `scripts/start_services.py`, bắt buộc proxy local & tự xoay khi lỗi, chạy tạo ảnh qua `scripts/muse2api_images.py`), Python có Pillow/pymediainfo, FFmpeg/FFprobe, VOICEVOX và thư viện draft trong source capcut-mate. Bước phối nhạc thêm Node.js/Magenta, checkpoint, NumPy và bộ mẫu theo [hướng dẫn MusicVAE](references/musicvae-capcut.md). Nhánh Z-Image local và ghép master qua API có runtime và deployer riêng. Các runtime, model và bộ mẫu lớn được cài trên từng máy.

## Nội dung repo

- `agents/`: thông tin hiển thị skill.
- `references/`: hướng dẫn dịch, phụ đề, nhạc, xử lý hình và CapCut.
- `scripts/`: công cụ kiểm SRT, tạo âm thanh, phối nhạc, chuẩn bị media, dựng/ghép timeline và cắt thẻ kết.
- `assets/`: font, nền phụ đề và mẫu piano nhỏ đang dùng bởi chế độ nhạc cũ.
- `windows-runtime.example.json`: cấu hình mẫu không chứa đường dẫn tài khoản của máy phát triển.

Đây là bản lưu thư mục skill, không phải toàn bộ môi trường sản xuất phim. Model, media nguồn, checkpoint, project CapCut, bản backup và các script thử nghiệm AnimeGAN/Filter D riêng ở thư mục dự án không được đóng gói. Các đường dẫn dự án trong tài liệu là ghi chép môi trường tham khảo, cần điều chỉnh khi chuyển máy. Chưa xác minh cài mới toàn bộ trên máy sạch.

## Kiểm tra trước khi dùng

Ví dụ kiểm phụ đề (chỉ đọc):

```powershell
python scripts/validate_srt.py phim.vi.srt --source phim.srt
```

Với dựng/ghép CapCut, chạy `--check-only` của builder tương ứng trước khi deploy, rồi mở project để kiểm hình, phụ đề và phát thử. Kiểm số học không thay cho nghe/xem duyệt. Script render cũ vẫn có trong repo để tương thích, nhưng không được gọi trong chế độ chỉ timeline.

## Tài nguyên bên thứ ba

Font Noto Serif CJK đi kèm [SIL Open Font License](assets/fonts/OFL.txt). Các runtime/model và thư viện bên ngoài giữ giấy phép riêng; xem nguồn trong `references/`. Không áp một giấy phép chung lên các thành phần bên thứ ba. Hai WAV piano được giữ như tài nguyên local hiện có; chưa có hồ sơ nguồn/giấy phép riêng trong thư mục skill, không coi chúng là mẫu CC0 chỉ vì bộ mẫu MusicVAE khác dùng CC0.

## Đồng bộ thay đổi

Repo được quản lý ngay trong thư mục skill. Sau khi sửa, kiểm `git diff` và danh sách tệp trước khi commit/push. Không thêm `windows-runtime.json`, thông tin đăng nhập, phim nguồn, runtime hay model vào Git.
