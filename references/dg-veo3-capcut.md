# Dựng tập bằng ảnh Muse2API và xuất thẳng MP4 bằng FFmpeg

Mỗi tập nhỏ xuất trực tiếp ra một file MP4 `1920×1080` (`50 fps`, H.264 + AAC) bằng `scripts/render_illustrated_ffmpeg.py` (không dùng CapCut PC Draft). Đặt tên file theo số thứ tự tự nhiên `1-100 tên` (ví dụ `1 <Tên>.mp4`, `2 <Tên>.mp4`, ..., `100 <Tên>.mp4` — **không** dùng `001`, `002`). Video Trung là nguồn đối chiếu lời, nhân vật và diễn biến. Chỉ ghép master khi người dùng yêu cầu.

## 1. Chuẩn bị tập và ảnh tham chiếu

- Dùng FFprobe để kiểm stream và thời lượng. Lấy phụ đề sẵn có trước. Với chữ gắn cứng hoặc thiếu phụ đề, kết hợp OCR/khung hình và ASR tiếng Trung có mốc thời gian. Đối chiếu lại người nói, câu ngắn, tên, số tiền và chữ trên đạo cụ. Lưu `source.zh.srt` và `episode.json` theo cùng ID. Với yêu cầu giữ nguyên truyện, thống nhất tên, cách xưng hô, đơn vị tiền và trang phục qua bảng nhân vật của series. Chỉ Nhật hóa khi được yêu cầu.
- `episode.json` có `source_srt`, `source_seconds`, `voices` (mỗi vai có `style`, `name`, `speed`, `pitch`), `role_labels` (ánh xạ `{"Role": "Tên 100% tiếng Nhật"}` — tuyệt đối không dùng tiếng Anh/tiếng Việt; kết hợp `--introduced-roles <series>/introduced-roles.json` trong `illustrated_timeline.py` để **mỗi nhân vật chỉ giới thiệu đúng 1 lần duy nhất trong cả series**, chap sau không lặp lại), `lines` (mỗi dòng `id`, `role`, `zh`, `ja`, `vi`) và `shots` (mỗi shot `at` tính bằng giây nguồn, `image` tương đối với thư mục tập). Shot đầu có `at: 0`. Dùng `role: null` cho cue chỉ hiện chữ. Giữ một bảng mốc cảnh để chọn góc Toàn–Trung–Cận và biết chính xác ai đang làm gì.
- Tách mỗi nhân vật/trang phục thành bộ tham chiếu đã duyệt (`character-refs/*.png`). Mô tả vai trò của từng ảnh trong prompt và gắn đúng người theo cảnh. Có thể tái dùng ảnh đã duyệt khi hành động, trang phục và diễn biến vẫn khớp. **Không cần agent mở xem lại contact sheet hay ảnh từng cảnh sau khi tạo** — chỉ kiểm tra tự động bằng script (đủ số file, đúng `2048×1152`, không lỗi) để chạy thẳng sang dựng draft với tốc độ tối đa; chỉ kiểm ảnh thủ công khi có lỗi hoặc khi người dùng yêu cầu.
- `dg-veo3-plan.json` khai báo `prompts` (tệp Markdown cạnh plan), `scenes` (mỗi mục có `id` dạng `01`, `references` chứa tối đa 4 ảnh dạng `{ "path": "character-refs/person-a.png", "role": "An An, outfit at restaurant" }`). Mỗi prompt bắt đầu bằng heading `## Cảnh 01`. Mặc định `muse-image`, 16:9 (2K `2048×1152`), `concurrency: 16` (4 tài khoản × 4 luồng mỗi tài khoản theo `MUSE2API_ACCOUNT_MAX_CONCURRENCY=4`; giá trị nhỏ hơn sẽ khiến mỗi tài khoản chỉ chạy 1 luồng). Ảnh thành phẩm nằm trong `illustrations-dg/scene-01.png`.
- **Quy tắc góc máy Toàn – Trung – Cận & bám người nói:** Tối thiểu **10–15 cảnh/tập** (`4–7s/ảnh`). Mỗi prompt phải chỉ rõ cỡ cảnh và góc máy (`Wide establishing shot`, `Medium two-shot`, `Over-the-shoulder shot`, `Close-up`, `Reaction close-up`, `Detail close-up`) tránh lặp một góc nhìn liên tiếp. Với cảnh chèn chi tiết (món ăn, hóa đơn, điện thoại, đồ vật) không có nhân vật, ghi rõ `absolutely no people, no hands and no faces in frame, only <đồ vật>` — nếu không muse.ai hay tự vẽ thêm người lạ không khớp bộ nhân vật. Prompt bối cảnh của chuyển thể Trung → Nhật phải mô tả không gian Nhật (ví dụ phòng riêng nhà hàng khách sạn Tokyo với shoji, đèn washi, ikebana, rèm noren), không dùng `Chinese restaurant`, bàn tròn hay đèn lồng đỏ trừ khi bảng khóa giữ yếu tố đó. Trong đối thoại, **nhân vật nào nói câu chính ở mốc thời điểm đó thì góc máy tập trung vào nhân vật đó** (hướng mặt 3/4 hoặc chính diện thấy rõ biểu cảm đang nói, hoặc OTS nhìn từ sau vai người nghe sang người nói).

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
# Nhiều tập cùng lúc (chung một hàng đợi 16 luồng, cảnh chậm của tập này không chặn tập sau):
python -X utf8 scripts/muse2api_images.py work/Tap01/dg-veo3-plan.json work/Tap02/dg-veo3-plan.json work/Tap03/dg-veo3-plan.json --group main
```

Chống treo / bị từ chối: mỗi cảnh có hạn riêng `--scene-timeout` (mặc định 360 s); quá hạn thì client huỷ task (`POST /admin/tasks/{id}/cancel`) rồi gửi lại. Cảnh bị muse.ai từ chối (`upstream_refused`), lỗi mạng hoặc timeout được tự gửi lại tối đa `--attempts` lần (mặc định 3). `--timeout` (mặc định 3600 s) là hạn tổng cho một plan. Nếu cảnh có ảnh tham chiếu bị từ chối liên tục, lần thử cuối tự bỏ ảnh tham chiếu và tạo chỉ từ mô tả chữ (muse.ai hay từ chối sửa từ ảnh tham chiếu nhưng vẫn vẽ được từ chữ). Phía server, muse2api tự nhận phương án thay thế khi muse.ai đề nghị "make a different shot instead", chỉ chờ quá hạn tối đa 1.5× `MUSE2API_IMAGE_TIMEOUT` và với ảnh chỉ xoay proxy 1 lần.

Dùng `--scene 01 --group pilot` để chạy một cảnh thử có tham chiếu khi bộ nhân vật mới cần kiểm. Một group nhận lại job ID và tiếp tục lấy kết quả khi gọi lại đúng plan. Dùng `--retry-failed` sau khi đã xử lý lỗi để chỉ gửi cảnh còn thiếu. Với prompt đã sửa hoặc ảnh đã có nhưng trượt QA, dùng group mới cùng `--scene ID`. Nếu POST thiếu job ID, xem queue trong app trước khi submit group mới. Nếu API báo thiếu tài khoản hoặc xác thực lỗi, kiểm app sẵn sàng bằng một yêu cầu nhỏ sau khi khắc phục. Khi cờ xóa watermark vẫn để sót dấu, thử xử lý riêng ảnh đó bằng tùy chọn chính thức của app hoặc chỉnh crop trong draft nếu giữ bố cục. Kiểm lại ảnh sau chỉnh.

## 3. Chốt nhịp sau VOICEVOX rồi mới phối nhạc

`edit.json` gồm `cuts` là các cặp `[bắt_đầu, kết_thúc]` tính bằng giây **sau VOICEVOX, trước khi cắt**, `labels` tùy chọn theo `[giây_nguồn, độ_dài_nguồn, chữ]`, và `bottom_crop_overrides` tùy chọn theo mã ảnh, ví dụ `{"08": 0.14}`. Dùng `cuts: []` để xem danh sách `gap_review_seconds` trước. Danh sách chỉ đánh dấu khoảng không lời từ 3 giây. Khi chọn cắt, giữ đủ thời gian cho thoại, phản ứng, hành động và chữ cần đọc. Xem chỗ chuyển shot, thử giữ khoảng 1,5–2,5 giây nếu phù hợp và để các nhịp im có lý do. Script từ chối cắt chạm cue, WAV có tiếng, nhãn chữ hoặc làm mất cả shot. Mặc định **luôn** tạo `edit.json` bằng `scripts/tighten_dialogue.py` (siết cue về hết giọng + 0.15s, cắt khoảng trống còn 0.25s mỗi bên, giữ ~2s cho shot mới và 1s đuôi); chỉ chỉnh tay thêm sau khi xem bản đầu. Với thẻ “Còn tiếp” đứng riêng, chốt điểm kết ở nguồn trước khi tạo package và giữ hết câu cuối.

```powershell
python -X utf8 scripts/prepare_capcut_audio.py "$ep/episode.json" "$ep/dry-v1"
python -X utf8 scripts/tighten_dialogue.py "$ep/episode.json" "$ep/dry-v1" "$ep/edit.json" --introduced-roles "$series/introduced-roles.json"
python -X utf8 scripts/illustrated_timeline.py "$ep/episode.json" "$ep/dry-v1" "$ep/edit.json" "$ep/edited-v1"
python -X utf8 scripts/prepare_illustrated_score.py --check-only
python -X utf8 scripts/prepare_illustrated_score.py "$ep/edited-v1" "$ep/audio-v1" --spotting "$ep/spotting.json"
```

Nếu chỉnh cuts sau lần xem đầu, dùng thư mục `edited-v2` và phiên bản audio tương ứng. Khi MusicVAE sẵn sàng, lập `spotting.json` với `cues` và `silence` theo **giây đã cắt** từ `picture-edit.json`. Cue nhạc có `id`, `from`, `to`, `mood`, `purpose`, tùy chọn `motif_index`. Khoảng im có `from`, `to`, `purpose`. Đọc [nhạc theo cảnh](nhac-theo-canh.md) và [cài/chạy MusicVAE](musicvae-capcut.md). Script sinh motif bằng CPU rồi phối WAV, fade và duck dưới thoại. Dùng `--motifs` để tái dùng ngân hàng motif của series. QA cả nhìn hình và nghe lời/nhạc.

`--music auto` là mặc định. Khi thiếu runtime, bước tạo package tiếp tục chỉ với lời Nhật và ghi nguyên nhân trong `music-status.json`. Dùng `--music required` nếu người dùng yêu cầu nhất định có MusicVAE, hoặc `--music off` khi người dùng muốn bản thoại. Khi runtime đã sẵn sàng mà chạy nhạc lỗi, sửa lỗi hoặc báo rõ tình trạng trước khi chọn giao bản thoại.

## 4. Render trực tiếp ra MP4 từng chap nhỏ bằng FFmpeg

Thay thế hoàn toàn bước tạo draft CapCut bằng `scripts/render_illustrated_ffmpeg.py`. Mặc định `--keyframes auto --keyframe-min-seconds 3.0 --render-fps 50` dùng supersampling 8K (`7680×4320`, `lanczos`) + đường cong `1 - (1 - p)^2.2` tạo chuyển động Ken Burns mượt không giật cho cảnh `>= 3.0s`, còn ảnh `< 3.0s` giữ tĩnh. Nhãn `"Tên nhân vật"` render kiểu thẻ manga trắng ngà bán trong suốt góc trên trái; phụ đề Nhật chữ trắng căn giữa trên dải nền tối bán trong suốt ở đáy (`y = 896`).

```powershell
python -X utf8 scripts/render_illustrated_ffmpeg.py "$ep/episode.json" "$ep/edited-el" "$ep/audio-el/package/pc-audio-package.json" --out-dir "output/deliveries" --episode-num 1 --series-name "TenBoPhim"
```

Lệnh trên xuất ra `1 TenBoPhim.mp4` và `1 TenBoPhim.ja.srt` (đánh số tự nhiên `1, 2, ..., 100`, không pad `001`/`002`). Kiểm tra tự động bằng `scripts/validate_srt.py` (`ok: true`) và `ffprobe` — không cần mở xem lại UI/ảnh thủ công sau khi render.

## 5. Đo thời gian

Ghi mốc giờ thực lúc bắt đầu xử lý từng tập và khi dự án qua QA. Ghi thời gian đọc/dịch nguồn, DG (gồm các lần thử lại nếu có), VOICEVOX, chuẩn bị nhịp, MusicVAE/đóng gói, ghi draft và QA. Có thể dùng `Measure-Command` cho từng lệnh, đồng thời giữ `elapsed_seconds` từ biên nhận DG, `music-status.json` và `timeline-qa.json`. Các stage chồng nhau được báo riêng, tổng thời gian cả lô là từ lúc bắt đầu đến khi tập cuối qua QA. Khi dùng ảnh/thoại cache, ghi rõ hạng mục đã tái dùng.
