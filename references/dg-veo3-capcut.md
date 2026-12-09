# Dựng tập bằng ảnh Muse2API trên CapCut PC

Mỗi tập có một draft 1920×1080, 25 fps. Dựng từ ảnh minh họa mới, thoại Nhật VOICEVOX, nhạc nền MusicVAE khi runtime sẵn sàng và một track phụ đề tiếng Nhật. Video Trung là nguồn đối chiếu lời, nhân vật và diễn biến. Mỗi lần dựng lại dùng tên draft có phiên bản mới. Chỉ ghép master hoặc xuất MP4 khi người dùng yêu cầu.

## 1. Chuẩn bị tập và ảnh tham chiếu

- Dùng FFprobe để kiểm stream và thời lượng. Lấy phụ đề sẵn có trước. Với chữ gắn cứng hoặc thiếu phụ đề, kết hợp OCR/khung hình và ASR tiếng Trung có mốc thời gian. Đối chiếu lại người nói, câu ngắn, tên, số tiền và chữ trên đạo cụ. Lưu `source.zh.srt` và `episode.json` theo cùng ID. Với yêu cầu giữ nguyên truyện, thống nhất tên, cách xưng hô, đơn vị tiền và trang phục qua bảng nhân vật của series. Chỉ Nhật hóa khi được yêu cầu.
- `episode.json` có `source_srt`, `source_seconds`, `voices` (mỗi vai có `style`, `name`, `speed`, `pitch`), `lines` (mỗi dòng `id`, `role`, `zh`, `ja`, `vi`) và `shots` (mỗi shot `at` tính bằng giây nguồn, `image` tương đối với thư mục tập). Shot đầu có `at: 0`. Dùng `role: null` cho cue chỉ hiện chữ. Giữ một bảng mốc cảnh để chọn góc Toàn–Trung–Cận và biết chính xác ai đang làm gì.
- Tách mỗi nhân vật/trang phục thành bộ tham chiếu đã duyệt. Mô tả vai trò của từng ảnh trong prompt và gắn đúng người theo cảnh. Có thể tái dùng ảnh đã duyệt khi hành động, trang phục và diễn biến vẫn khớp. Kiểm contact sheet theo thứ tự chiếu, chú ý nhận dạng, số người, tay/đạo cụ, bố cục, khung ảnh và góc chứa watermark.
- `dg-veo3-plan.json` khai báo `prompts` (tệp Markdown cạnh plan), `scenes` (mỗi mục có `id` dạng `01`, `references` chứa tối đa 4 ảnh dạng `{ "path": "character-refs/person-a.png", "role": "An An, outfit at restaurant" }`). Mỗi prompt bắt đầu bằng heading `## Cảnh 01`. Mặc định `muse-image`, 16:9 (2K `2048×1152`), `concurrency: 4`. Ảnh thành phẩm nằm trong `illustrations-dg/scene-01.png`.
- **Quy tắc góc máy Toàn – Trung – Cận & bám người nói:** Tối thiểu **10–15 cảnh/tập** (`4–7s/ảnh`). Mỗi prompt phải chỉ rõ cỡ cảnh và góc máy (`Wide establishing shot`, `Medium two-shot`, `Over-the-shoulder shot`, `Close-up`, `Reaction close-up`, `Detail close-up`) tránh lặp một góc nhìn liên tiếp. Trong đối thoại, **nhân vật nào nói câu chính ở mốc thời điểm đó thì góc máy tập trung vào nhân vật đó** (hướng mặt 3/4 hoặc chính diện thấy rõ biểu cảm đang nói, hoặc OTS nhìn từ sau vai người nghe sang người nói).

## 2. Chạy SurfProxyManager + Muse2API Image Generation (bắt buộc proxy local)

Trước khi tạo ảnh, luôn khởi động đồng thời **SurfProxyManager** (`./SurfProxyManager`, `http://127.0.0.1:8686`) và **Muse2API** (`./muse2api`, `http://127.0.0.1:18610/v1`) bằng `python -X utf8 scripts/start_services.py`. Mỗi Chrome/BrowserContext của Muse2API bắt buộc gắn proxy local từ `SurfProxyManager` (`MUSE2API_SURF_PROXY_REQUIRED=true`), tự kiểm tra `CONNECT muse.ai:443`, tự xoay sang proxy online khác nếu lỗi và **từ chối tạo ảnh khi không có proxy sống**. Khóa API tự đọc từ `./muse2api/data/api_key` hoặc biến `MUSE2API_API_KEY`. Ảnh tham chiếu (tối đa 4 ảnh/cảnh) được mã hóa thành `data:image/...;base64,...` gửi qua `POST /v1/images/generations` (`model: "muse-image"`, `size: "16:9"`, `async: true`). Sau khi tạo xong toàn bộ ảnh, chạy `python -X utf8 scripts/start_services.py --stop` để đóng Chromium giải phóng RAM.

Từ thư mục skill, dùng Python đã cài Pillow. Ví dụ thư mục tập là `work/Tap01`:

```powershell
$env:NO_PROXY = "127.0.0.1,localhost"
$ep = 'work/Tap01'
python -X utf8 scripts/start_services.py
python -X utf8 scripts/muse2api_images.py --health
python -X utf8 scripts/muse2api_images.py "$ep/dg-veo3-plan.json" --check-only
python -X utf8 scripts/muse2api_images.py "$ep/dg-veo3-plan.json" --group main
```

Dùng `--scene 01 --group pilot` để chạy một cảnh thử có tham chiếu khi bộ nhân vật mới cần kiểm. Một group nhận lại job ID và tiếp tục lấy kết quả khi gọi lại đúng plan. Dùng `--retry-failed` sau khi đã xử lý lỗi để chỉ gửi cảnh còn thiếu. Với prompt đã sửa hoặc ảnh đã có nhưng trượt QA, dùng group mới cùng `--scene ID`. Nếu POST thiếu job ID, xem queue trong app trước khi submit group mới. Nếu API báo thiếu tài khoản hoặc xác thực lỗi, kiểm app sẵn sàng bằng một yêu cầu nhỏ sau khi khắc phục. Khi cờ xóa watermark vẫn để sót dấu, thử xử lý riêng ảnh đó bằng tùy chọn chính thức của app hoặc chỉnh crop trong draft nếu giữ bố cục. Kiểm lại ảnh sau chỉnh.

## 3. Chốt nhịp sau VOICEVOX rồi mới phối nhạc

`edit.json` gồm `cuts` là các cặp `[bắt_đầu, kết_thúc]` tính bằng giây **sau VOICEVOX, trước khi cắt**, `labels` tùy chọn theo `[giây_nguồn, độ_dài_nguồn, chữ]`, và `bottom_crop_overrides` tùy chọn theo mã ảnh, ví dụ `{"08": 0.14}`. Dùng `cuts: []` để xem danh sách `gap_review_seconds` trước. Danh sách chỉ đánh dấu khoảng không lời từ 3 giây. Khi chọn cắt, giữ đủ thời gian cho thoại, phản ứng, hành động và chữ cần đọc. Xem chỗ chuyển shot, thử giữ khoảng 1,5–2,5 giây nếu phù hợp và để các nhịp im có lý do. Script từ chối cắt chạm cue, WAV có tiếng, nhãn chữ hoặc làm mất cả shot. Với thẻ “Còn tiếp” đứng riêng, chốt điểm kết ở nguồn trước khi tạo package và giữ hết câu cuối.

```powershell
python -X utf8 scripts/prepare_capcut_audio.py "$ep/episode.json" "$ep/dry-v1"
python -X utf8 scripts/illustrated_timeline.py "$ep/episode.json" "$ep/dry-v1" "$ep/edit.json" "$ep/edited-v1"
python -X utf8 scripts/prepare_illustrated_score.py --check-only
python -X utf8 scripts/prepare_illustrated_score.py "$ep/edited-v1" "$ep/audio-v1" --spotting "$ep/spotting.json"
```

Nếu chỉnh cuts sau lần xem đầu, dùng thư mục `edited-v2` và phiên bản audio tương ứng. Khi MusicVAE sẵn sàng, lập `spotting.json` với `cues` và `silence` theo **giây đã cắt** từ `picture-edit.json`. Cue nhạc có `id`, `from`, `to`, `mood`, `purpose`, tùy chọn `motif_index`. Khoảng im có `from`, `to`, `purpose`. Đọc [nhạc theo cảnh](nhac-theo-canh.md) và [cài/chạy MusicVAE](musicvae-capcut.md). Script sinh motif bằng CPU rồi phối WAV, fade và duck dưới thoại. Dùng `--motifs` để tái dùng ngân hàng motif của series. QA cả nhìn hình và nghe lời/nhạc.

`--music auto` là mặc định. Khi thiếu runtime, bước tạo package tiếp tục chỉ với lời Nhật và ghi nguyên nhân trong `music-status.json`. Dùng `--music required` nếu người dùng yêu cầu nhất định có MusicVAE, hoặc `--music off` khi người dùng muốn bản thoại. Khi runtime đã sẵn sàng mà chạy nhạc lỗi, sửa lỗi hoặc báo rõ tình trạng trước khi chọn giao bản thoại.

## 4. Kiểm và tạo draft chỉnh sửa được

Điền `capcut_pc.upstream_dir` và `capcut_pc.draft_root` trong cấu hình máy. Nhánh này nhập thư viện `src.pyJianYingDraft` từ source capcut-mate qua Python với Pillow và pymediainfo. Dùng CapCut PC đã khởi tạo thư mục draft và có `root_meta_info.json`. Để CapCut rảnh khi đăng ký project. Nhánh này ghi draft trực tiếp nên các lệnh dưới đây chỉ cần source thư viện, media đã chuẩn bị và thư mục project.

```powershell
$r = Get-Content windows-runtime.json -Raw -Encoding UTF8 | ConvertFrom-Json
$p = @("$ep/episode.json", "$ep/edited-v1", "$ep/audio-v1/package/pc-audio-package.json", '--edit', "$ep/edit.json")
python -X utf8 scripts/build_illustrated_capcut.py @p --check-only
python -X utf8 scripts/build_illustrated_capcut.py @p --project-name Tap01_JA_VI_DG_16x9_v1 --output "$ep/delivery-v1" --draft-root $r.capcut_pc.draft_root --capcut-mate $r.capcut_pc.upstream_dir
```

Kiểm hình phủ kín timeline; thoại, nhạc và phụ đề là clip native riêng. Chỉ thêm track phụ đề tiếng Nhật (cỡ `7.8`, căn giữa dải nền tại `transform_y = -0.66`), tối đa hai dòng. Builder ngắt dòng theo font và tắt tự ngắt dòng của CapCut. Kiểm câu dài nhất trong UI, bắt đầu/kết thúc, chỗ ripple và mép ảnh bị crop. Kiểm đủ SRT Nhật, file media nội bộ, track nhạc (khi MusicVAE đã tạo), và cập nhật kết quả UI riêng nếu thật sự xem/nghe được. Lưu `timeline-qa.json`, `music-status.json` và tên draft. Báo watermark nào còn thấy qua kiểm ảnh.

## 5. Đo thời gian

Ghi mốc giờ thực lúc bắt đầu xử lý từng tập và khi dự án qua QA. Ghi thời gian đọc/dịch nguồn, DG (gồm các lần thử lại nếu có), VOICEVOX, chuẩn bị nhịp, MusicVAE/đóng gói, ghi draft và QA. Có thể dùng `Measure-Command` cho từng lệnh, đồng thời giữ `elapsed_seconds` từ biên nhận DG, `music-status.json` và `timeline-qa.json`. Các stage chồng nhau được báo riêng, tổng thời gian cả lô là từ lúc bắt đầu đến khi tập cuối qua QA. Khi dùng ảnh/thoại cache, ghi rõ hạng mục đã tái dùng.
