# Hướng dẫn AI tự cài đặt & chạy pipeline trên máy mới

Tài liệu này dùng để giao cho AI trên **máy Windows mới** tự động kiểm tra môi trường, cài đặt toàn bộ dependency (bao gồm **SurfProxyManager** tại `./SurfProxyManager` và **Muse2API** tích hợp sẵn tại `./muse2api`), khởi động đồng thời proxy local + server tạo ảnh 2K (`2048×1152`, **bắt buộc qua proxy, tự xoay khi lỗi**), và dựng project **CapCut PC** hoàn chỉnh chỉ với **1 lần gọi**.

---

## Prompt mẫu để gọi AI 1 lần trên máy mới

Copy nguyên đoạn dưới đây gửi cho AI trong workspace của repo này:

> Hãy đọc `SETUP_NEW_MACHINE_AI.md`, `SKILL.md` và `references/dg-veo3-capcut.md`. Tự kiểm tra môi trường máy hiện tại, cài đặt `muse2api` trong `./muse2api` và các thư viện Python cần thiết, khởi động đồng thời `./SurfProxyManager` và `./muse2api` qua `scripts/start_services.py` (chế độ bắt buộc gắn proxy local & tự xoay khi lỗi), kiểm tra `VOICEVOX` / `FFmpeg` / `MusicVAE` / `CapCut`, rồi xử lý video `<ĐƯỜNG_DẪN_VIDEO_HOẶC_FOLDER>` thành draft CapCut hoàn chỉnh (không render MP4). Nếu thiếu tunnel proxy trong `SurfProxyManager`, thiếu đăng nhập `muse.ai` hoặc `VOICEVOX` chưa bật thì báo đúng bước đang chờ tôi thao tác.

---

## Quy trình AI phải tự thực hiện theo thứ tự

### Bước 1 — Kiểm tra công cụ nền trên máy mới
Chạy một lệnh kiểm tra nhanh xem máy đã có đủ hay thiếu món nào:
- **Python 3.12+** (`python --version`)
- **FFmpeg & FFprobe** (`ffmpeg -version`, `ffprobe -version`)
- **Node.js** (nếu bật MusicVAE CPU — xem `references/musicvae-capcut.md`)
- **VOICEVOX Engine** đang chạy tại `http://127.0.0.1:50021/version`
- **CapCut PC** đã mở ít nhất 1 lần để có thư mục `$env:LOCALAPPDATA\CapCut\User Data\Projects\com.lveditor.draft\root_meta_info.json`
- **Thư viện `capcut-mate`** (kiểm tra đường dẫn `capcut_pc.upstream_dir` trong `windows-runtime.json`, hoặc tạo từ `windows-runtime.example.json`)

> Nếu thiếu `FFmpeg`, `Node.js`, `VOICEVOX` hoặc `capcut-mate`, báo rõ tên phần mềm thiếu hoặc cài bằng `winget` / `pip` nếu khả dụng, không tự ý bỏ qua âm thầm.

---

### Bước 2 — Cài đặt Muse2API (từ `./muse2api` trong repo)

1. Tạo môi trường ảo và cài package `muse2api` ở chế độ editable (đã có sẵn bản lấy ảnh gốc **2K `2048×1152`** từ lightbox trong `muse2api/src/muse2api/drivers/browser/{dom,driver}.py`):

```powershell
cd muse2api
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\playwright.exe install chromium
```

2. Tạo `muse2api\.env` từ `muse2api\.env.example` nếu chưa có, đảm bảo tối thiểu các biến sau:

```ini
MUSE2API_DRIVER=browser
MUSE2API_PORT=18610
MUSE2API_BROWSER_PROFILE_DIR=
MUSE2API_ACCOUNT_MAX_CONCURRENCY=4
MUSE2API_POOL_STRATEGY=affinity
MUSE2API_POOL_ACQUIRE_TIMEOUT=60
MUSE2API_SURF_PROXY_URL=http://127.0.0.1:8686
MUSE2API_SURF_PROXY_REQUIRED=true
MUSE2API_SURF_PROXY_SCHEME=http
MUSE2API_SURF_PROXY_COOLDOWN=90
MUSE2API_SURF_PROXY_MAX_ROTATIONS=3
```

3. **Kiểm tra tài khoản `muse.ai` (`muse2api\data\accounts.json`):**
   - Nếu `muse2api\data\accounts.json` chưa có tài khoản nào: **DỪNG và hướng dẫn người dùng** chạy `.\.venv\Scripts\python.exe import_account.py` (hoặc đăng nhập `muse.ai` theo hướng dẫn trong `muse2api\README.md`) để nạp tối thiểu 1 tài khoản. Không tự vượt đăng nhập/CAPTCHA.

---

### Bước 3 — Cài đặt dependency cho repo `dich-thuat`

Từ thư mục gốc của repo:

```powershell
python -m pip install --upgrade pip
python -m pip install pillow pymediainfo numpy faster-whisper rapidocr-onnxruntime opencv-python-headless
```

Nếu chưa có `windows-runtime.json`, sao chép từ `windows-runtime.example.json` và điền đúng đường dẫn `ffmpeg`, `ffprobe`, `capcut_pc.draft_root`, `capcut_pc.upstream_dir` (`capcut-mate`).

---

### Bước 4 — Khởi động đồng thời SurfProxyManager + Muse2API (chế độ bắt buộc Proxy)

`./SurfProxyManager` chạy thuần Python stdlib + `bin/wireproxy.exe` (không cần `pip install`). Đảm bảo đã có ít nhất 1 tunnel proxy sẵn sàng trên giao diện `http://127.0.0.1:8686` (file cấu hình nằm trong `SurfProxyManager/data/`).

**Quan trọng trên Windows có proxy hệ thống:** luôn đặt `NO_PROXY=127.0.0.1,localhost` khi gọi loopback, và dùng `scripts/start_services.py` để bật cả 2 dịch vụ cùng lúc:

```powershell
$env:NO_PROXY = "127.0.0.1,localhost"
$env:no_proxy = "127.0.0.1,localhost"
python -X utf8 scripts/start_services.py
python -X utf8 scripts/muse2api_images.py --health
```

- `scripts/start_services.py` sẽ tự khởi động `SurfProxyManager` (`127.0.0.1:8686`), tự bật các tunnel đang tắt, kiểm tra kết nối thực tế `CONNECT muse.ai:443` qua từng proxy, rồi mới khởi động `muse2api` (`127.0.0.1:18610`) ở chế độ **`MUSE2API_SURF_PROXY_REQUIRED=true`**.
- **Không bao giờ tạo ảnh khi không có proxy:** nếu `SurfProxyManager` tắt hoặc không còn tunnel sống, cả `muse2api` lẫn `scripts/muse2api_images.py` đều từ chối tạo ảnh (`ProxyUnavailableError`). Nếu một proxy bị lỗi khi đang tạo ảnh, `muse2api` tự đánh dấu cooldown và xoay sang proxy online khác.
- **Giải phóng RAM sau khi tạo xong ảnh:** chạy `python -X utf8 scripts/start_services.py --stop` để dừng `muse2api` và Chromium.

---

### Bước 5 — Quy trình chuẩn chạy 1 tập (hoặc hàng loạt) ra Draft CapCut

1. **Ingest nhanh (`FFmpeg` 1 lượt + `Whisper small beam_size=1` song song `RapidOCR`)**: trích `source-audio-16k.wav`, frame `1fps`, tạo `asr.json`, `ocr.json` và 1 ảnh tóm tắt `overview-4s.jpg`.
2. **Soạn kịch bản (`source.zh.srt`, `episode.json`, `dg-veo3-plan.json`, `dg-veo3-prompts.md`)**:
   - Đọc `asr.json`, `ocr.json`, `overview-4s.jpg`.
   - Kiểm tra độ dài phụ đề khớp font `assets/fonts/NotoSerifCJKjp-Bold.otf` (tối đa 2 dòng).
   - Đặt `"concurrency": 4` (hoặc `4 × số_tài_khoản_muse` nếu đã nạp nhiều tài khoản).
   - Kiểm tra `python -X utf8 scripts/validate_srt.py "<ep>/source.zh.srt"` và `python -X utf8 scripts/muse2api_images.py "<ep>/dg-veo3-plan.json" --check-only`.
3. **Chạy song song Audio/MusicVAE với Muse2API:**
   - **Nhánh Audio (CPU):** `prepare_capcut_audio.py` (VOICEVOX) → `illustrated_timeline.py` (inspect & cắt khoảng lặng) → `prepare_illustrated_score.py` (CPU MusicVAE).
   - **Nhánh Ảnh (`Muse2API`):** `python -X utf8 scripts/muse2api_images.py "<ep>/dg-veo3-plan.json" --group main` (hỗ trợ `--retry-failed` nếu thiếu cảnh; mặc định lưu PNG **`2048×1152`** vào `illustrations-dg/scene-XX.png`).
4. **QA hình ảnh & Dựng Draft CapCut (`timeline_only`):**
   - Tạo `qa-contact.jpg`, kiểm tra nhân vật/trang phục/bối cảnh.
   - Chạy **tuần tự từng tập** `scripts/build_illustrated_capcut.py` (tránh đụng khóa `root_meta_info.json` của CapCut) rồi kiểm tra cả `.ja.srt` và `.vi.srt` qua `scripts/validate_srt.py`.
