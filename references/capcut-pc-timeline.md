# CapCut PC: chỉ tạo timeline chỉnh sửa được

Dùng cho quy trình Z-Image local hoặc tích hợp capcut-mate qua REST: tạo timeline CapCut PC chỉnh sửa được, không tự render. Yêu cầu xuất video rõ ràng của người dùng mới mở bước export. Trong chế độ timeline, không gọi gen_video, Export, auto-render, film.ps1 render hay episode.py render. FFmpeg chỉ đọc nguồn, chuẩn bị WAV và kiểm media.

Với dựng ảnh Muse2API, đọc [quy trình dựng draft trực tiếp](dg-veo3-capcut.md).

## Runtime và nguồn API

Nguồn chính: https://github.com/Hommy-master/capcut-mate. Dự án tham khảo của người dùng: D:/CODE_2026/AUTO_CAPCUT/Auto_Capcut_pro, đặc biệt internal/capmate và internal/capcut. Không sửa app tham khảo để dựng phim.

Bản upstream được clone riêng trong E:/LAM HOANG FILM/TuyenDuongTroVe-ZImage-CapCut/runtime/capcut-mate-upstream. Chạy Python UTF-8, uvicorn chỉ trên 127.0.0.1:30018, giữ cấu hình xác thực gốc. API local so với dịch vụ cloud là hai phạm vi khác nhau; không tắt xác thực hoặc công khai cổng mạng.

Lấy schema thật từ /openapi.json. Tại lần kiểm 2026-11-29 có 40 endpoint, trong khi YAML tĩnh liệt kê 34. Lưu capcut-openapi-runtime.json và capcut-api-catalog.json để đối chiếu. Đọc implementation khi README và schema không khớp; không suy tham số theo tên API.

## Các API dùng cho timeline

- create_draft: width/height; trả draft_url chứa draft_id. URL cloud-shaped chỉ là định danh của thư viện, mọi lời gọi tác vụ này vẫn tới loopback.
- add_images: image_infos là chuỗi JSON của image_url,width,height,start,end. Thời gian microsecond. Một lần gọi tạo một track ảnh có nhiều segment.
- add_audios: audio_infos là chuỗi JSON của audio_url,start,end,duration,volume. Tách clip thoại theo vai; nhạc cue riêng có thể chỉnh sửa. Không nhập cả stem đầy đủ cùng clip thành phần.
- add_captions: captions là chuỗi JSON của text,start,end,font_size. Chỉ dùng track phụ đề Nhật (JA). Font local phải được gắn cả material lẫn style lồng trong content; kiểm glyph thật trong CapCut.
- add_keyframes: keyframes là chuỗi JSON của segment_id,property,offset,value. offset tương đối với segment, đơn vị microsecond. Dùng UNIFORM_SCALE, KFTypePositionX, KFTypePositionY; không dùng cú pháp position.x/time giả định.
- save_draft: ghi draft_content và draft_meta_info vào output/draft. Chưa có nghĩa đã deploy hoặc kiểm UI.

API còn hỗ trợ video/sticker/effect/filter/mask/beauty/text style; các API tra cứu và chuyển đổi infos; các API cloud render bị loại khỏi allowlist tác vụ. Không áp dụng hiệu ứng hoặc transition chỉ vì API có sẵn; giữ logic câu chuyện và mốc thoại.

## Chuỗi thực hiện

1. Đối chiếu nguồn bằng caption/fullframe/audio, khóa mapping, ledger và episode.json. ASR/OCR thô không phải nguồn đã duyệt. Kiểm hình mới Z-Image, giới tính/nhân vật, quần áo, vị trí, props và các thời điểm thông tin được tiết lộ.
2. prepare_capcut_audio.py tạo VOICEVOX và timeline sau giãn thoại. musicvae_arrange.py dùng mốc nguồn rồi warp sang timeline mới. prepare_pc_audio_package.py tách WAV từng câu/cue, xác minh tái ghép thoại byte-exact. QA số không thay nghe duyệt.
3. Dùng scripts/build_pc_timeline.py trong skill; bản tại gốc series đang chạy được giữ để tái lập các phiên bản cũ. Chỉ 6 API authoring được allowlist; asset phục vụ bằng HTTP loopback có whitelist, HEAD/GET, tắt server sau khi tải xong. Không upload cloud.
4. Sắp shots theo at, đổi mọi thời gian nguồn bằng cùng warp25fps, không dùng mốc nguồn trực tiếp trên TTS đã giãn. Track ảnh phủ kín từ0 đến hết, cue trong phạm vi, sub khớp nội dung và role của audio package.
5. Lưu media phụ thuộc lâu dài vào TapNN/capcut-pc-vX/assets, thay đường dẫn cache trước khi deploy. Kiểm mọi file media tồn tại. Giữ fonts, provenance, api-calls.json, timeline-qa.json.
6. Deploy bằng pc-deployer.exe được build từ Go compatibility/deployer của dự án tham khảo. Tên project là PREFIX_TapNN_ZImage_MusicVAE_vX; dùng prefix đúng cấu hình deployer hoặc tên series. Sao lưu root_meta_info trước khi append; giữ dự án khác, từ chối ghi đè dự án đã có. CapCut9.x cần metadata và Timelines mirror phù hợp.
7. Mở dự án trong CapCut PC và kiểm duration, media online, crop, ký tự Nhật, thứ tự layer, nhạc/thoại. Nếu UI unavailable, ghi structure_validated_ui_review_pending; không đánh dấu đã xem/nghe. Không render để làm QA.

## Series và bàn giao

Ảnh phong cảnh/phòng trống dùng prompt riêng chỉ mô tả môi trường; bỏ prefix có faces, romantic drama hoặc proportions vì Z-Image có thể tự thêm người. Các cảnh có người phải QA số nhân vật, vai trò và props. Khi chụp qua kính trước, tài xế xe tay lái phải nằm bên TRÁI ảnh; khi nhìn từ ghế sau, tài xế nằm bên PHẢI ảnh. Không đánh đồng vị trí trên màn hình với phía vật lý của xe.

Portrait đơn dùng `solo portrait, unobstructed foreground, gaze directed left/right`, tránh nhắc `someone outside frame` hay `unseen friend` vì model vẫn có thể vẽ thêm người đó. Prefix dùng `cel-shaded color`, không dùng `faces` số nhiều. Nếu tư thế đứng/ngồi có ý nghĩa cốt truyện, mô tả toàn thân và bàn chân trên nền; ảnh đứng xin lỗi không được thay bằng đôi người ngồi cạnh bàn. Loại hoặc crop phần sai sau khi xem ảnh thật, không coi prompt là bằng chứng ảnh đã đúng. Có thể tái dùng ảnh đã duyệt cùng cảnh khi đúng vai, thời điểm, trang phục và hành động; lưu ảnh không dùng cùng lý do QA.

Builder hỗ trợ `crop_end` cho chuyển động máy chậm, mặc định bằng crop đầu nếu không có. Dùng push nhỏ có chủ đích, kiểm cả hai đầu và không cắt mặt/tay quan trọng. `flip_x` lưu bằng trường native `clip.flip.horizontal`, vẫn chỉnh được trong CapCut; tọa độ crop tính trên ảnh đã lật. Chỉ lật khi không đảo chi tiết trái/phải có ý nghĩa trong câu chuyện (ví dụ lời hứa đánh bi-a bằng tay trái). Giữ snapshot episode/audio package tại thời điểm dựng để truy nguồn phiên bản.

Theo dõi đủ số tập được giao: nguồn, bản dịch, art QA, voice/music package, PC draft, UI QA và nghe duyệt. Không coi một tập mẫu là cả series. Mọi điểm chưa xác minh được ghi trong ledger và open-review.json, đưa vào snapshot/báo cáo dựng, không gắn cảnh báo vào phụ đề sạch. Đầu ra là project có ảnh/thoại/nhạc/text riêng; MP4 phẳng không thay được timeline. Giao draft từng tập. Khi người dùng yêu cầu ghép, dùng [quy trình master](capcut-pc-master.md). Tập mới nối cuối master hiện tại, giữ chỉnh sửa đã có, lưu phiên bản và chống nối trùng. Không tự render; chỉ xuất một lượt khi người dùng yêu cầu.

## Lệnh dùng lại từ skill

Runtime của máy nằm trong windows-runtime.json, mục capcut_pc: api, upstream_dir, deployer, draft_root và default_project_prefix. Đây là các đường dẫn cài đặt trên máy hiện tại, không phải yêu cầu mọi dự án phải nằm cùng ổ/thư mục. Khi chuyển máy, phát hiện lại runtime, CapCut và draft root; không dùng đường dẫn cache tạm làm media lâu dài. Builder hỗ trợ ghi đè các đường dẫn qua CLI. API chỉ nhận loopback; giữ cấu hình xác thực upstream hiện có.

Ví dụ dưới đây dùng một tập đã chuẩn bị trong thư mục dự án hiện hành. Chọn đúng package phiên bản đã chốt; không tự chọn theo tên sắp xếp hoặc thời gian sửa file.

```powershell
$skillDir = Join-Path $env:USERPROFILE '.codex\skills\dich-thuat'
$runtime = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $skillDir 'windows-runtime.json') | ConvertFrom-Json
$episodeDir = (Resolve-Path '.\TapNN').Path
$packageFile = Join-Path $episodeDir 'pc-audio-package-v1\pc-audio-package.json'
$builder = Join-Path $skillDir 'scripts\build_pc_timeline.py'
& $runtime.python -X utf8 $builder $episodeDir $packageFile --check-only
# Chỉ chạy bước dưới khi preflight đạt và tranh/nguồn đã được kiểm.
& $runtime.python -X utf8 $builder $episodeDir $packageFile --project-prefix TEN_SERIES --version v1 --deploy
```

Đối số đầu là thư mục chứa episode.json, không phải đường dẫn episode.json. --check-only chỉ kiểm đầu vào local, không gọi API, không tạo project và không thay kiểm trong UI. Nếu output/project cùng phiên bản đã tồn tại, xem lại báo cáo rồi chọn phiên bản mới; không ghi đè hoặc tự tạo project trùng sau một lần chạy có kết quả chưa rõ.

Khi người dùng chọn ảnh từ bộ lọc thay cho diffusion, builder nhận `--image-label FilterD` để tên project và track phản ánh đúng nguồn ảnh; mặc định vẫn là `ZImage`. Tham số này chỉ đặt tên, không tự lọc ảnh. Phải tạo ảnh Filter D trước: `stylization(65,0.35)` pha0,82 với nguồn0,18, rồi pha kết quả0,42 với `edgePreservingFilter(flags=1,40,0.22)`0,58. Giữ hình học nguồn, cùng preset trong cảnh; không gọi model caption/diffusion. Bản thử tập01 ở `Experiments/filterD-Tap01-v1` có script chọn khung theo thay đổi ảnh, xử lý4worker CPU, cache, QA và canvas. Tăng số ảnh không làm đổi mốc thoại: vẫn dùng warp từ audio package. Trial riêng không tự thay master; không render video.

Đầu ra TapNN/capcut-pc-vX gồm assets, draft_content.json, draft_meta_info.json, episode-input.json, audio-package-input.json, api-calls.json và timeline-qa.json; có source-open-review-input.json khi còn điểm nguồn chưa xác minh. Báo cáo pc_project là đường dẫn dự án đã deploy. Giữ cả thư mục assets trên ổ dự án, không chỉ sao chép metadata CapCut.

## Kiểm tra nhập âm thanh và tư thế nhân vật

Đối chiếu các clip audio trong draft với snapshot package bằng hash file, vai/track, số clip và start_us; kiểm source_timerange, speed=1 và volume=1 vì file đã cân mức. Capcut-mate có thể giới hạn cuối segment theo duration media được probe làm tròn mili giây: ghi sai lệch thực tế, chỉ chấp nhận phần cắt đuôi dưới1ms khi hash và mốc bắt đầu vẫn chính xác. Sai lệch lớn hơn, clip thừa/thiếu hoặc hash khác phải điều tra. Kiểm file giống nhau không có nghĩa đã nghe duyệt.

Chỉ dùng `solo portrait` cho cận thoại/phản ứng. Với cảnh nằm trên giường hoặc bàn trượt sửa xe, đi bộ, với tay hoặc thao tác đồ vật, dùng `unobstructed view of the action` và nêu rõ tư thế/vị trí tay, đầu, chân; prefix portrait có thể khiến model vẽ ngồi hoặc đứng thay vì nằm. Khi tái dùng ảnh từ tập trước, mang theo crop đã loại người thừa nếu crop đó còn đúng nội dung cảnh mới.

Với cận trong xe, mô tả rõ camera ở trong cabin, tựa đầu ngay sau nhân vật, trần xe và kính cửa đóng. Tránh lặp mô tả toàn chiếc SUV đỗ ngoài đường trong prompt chân dung vì model có thể đặt người ngoài xe hoặc mở toàn bộ cửa. Kiểm số vô-lăng, ghế trước/sau và dây an toàn bằng ảnh thật; chỉ ghi “tay lái phải” trong prompt không đủ xác minh kết quả.

Khi dự án native đã thay đổi sau deploy, so với bản draft lưu lúc dựng trước khi sửa. Có thể gặp target duration âm thanh làm tròn lên đúng khung 25fps trong khi source duration, hash, start, speed và volume giữ nguyên. Chỉ chấp nhận khi target bằng source hoặc đúng ceil(source/40000)*40000 microsecond, đồng thời kiểm nguồn audio theo package như trên; báo riêng số clip này. Không tự ghi đè thay đổi của người dùng, không suy ra đã nghe duyệt hoặc ứng dụng nào đã ghi chỉ từ metadata.
