"""Render an illustrated 16:9 episode directly to MP4 via FFmpeg (replacing CapCut PC draft)."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from film_picture import timestamp
from illustrated_timeline import FPS, read, write

WIDTH, HEIGHT = 1920, 1080
FONT = SCRIPTS.parent / "assets/fonts/NotoSerifCJKjp-Bold.otf"

PRESETS = (
    # (s0, s1, x0, x1, y0, y1) matching build_illustrated_capcut.py
    (1.00, 1.05, 0.0, 0.0, 0.0, 0.0),         # zoom_in
    (1.07, 1.01, 0.025, -0.015, 0.0, 0.0),    # zoom_out_pan_left
    (1.06, 1.06, 0.0, 0.0, -0.025, 0.025),    # pan_up
    (1.06, 1.06, -0.03, 0.03, 0.0, 0.0),      # pan_lr
    (1.01, 1.06, -0.015, 0.02, 0.0, 0.0),     # zoom_in_pan_right
)


def scaled_preset(preset, speed):
    """Scale a Ken Burns preset's zoom/pan travel by `speed`, keeping zoom >= 1.0 (no black edges)."""
    s0, s1, x0, x1, y0, y1 = preset
    ds = (s1 - s0) * speed
    lo = min(s0, s0 + ds)
    shift = max(0.0, 1.0 - lo)
    s0, s1 = s0 + shift, s0 + ds + shift
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    dx, dy = (x1 - x0) * speed / 2, (y1 - y0) * speed / 2
    return (round(s0, 4), round(s1, 4), round(xm - dx, 4), round(xm + dx, 4), round(ym - dy, 4), round(ym + dy, 4))


MAX_CAPTION_PX = 1640
NO_LINE_START = "、。！？ーっゃゅょァィゥェォッャュョ」』）…"
NO_LINE_END = "「『（"


def _is_hiragana(char):
    return "ぁ" <= char <= "ゖ"


def line_breaks(text):
    """Break positions as (after punctuation, at a phrase start, anywhere legal).

    Japanese phrases nearly always start where hiragana (particle or verb ending)
    meets kanji, katakana or an opening bracket, so breaking there never cuts a
    name or a loanword in half.
    """
    legal = [i for i in range(1, len(text))
             if text[i] not in NO_LINE_START and text[i - 1] not in NO_LINE_END]
    punctuation = [i for i in legal if text[i - 1] in "、。！？…」』）"]
    phrase = [i for i in legal
              if _is_hiragana(text[i - 1]) and not _is_hiragana(text[i])
              # honorific お/ご belongs to the word after it
              and text[i - 1] not in "おご"]
    return punctuation, phrase, legal


def fit_two_lines(text, size):
    punctuation, phrase, legal = line_breaks(text)
    # Shrink a little rather than cut a word; a mid-word break is the last resort.
    passes = (((punctuation, phrase), size * 0.8), ((legal,), 4))
    for tiers, smallest in passes:
        for step in range(round((size - smallest) / 0.2) + 1):
            point = round(size - step * 0.2, 1)
            px = round(point * 11)
            font = ImageFont.truetype(str(FONT), px)
            if font.getlength(text) <= MAX_CAPTION_PX:
                return text, px
            for tier in tiers:
                if not tier:
                    continue
                width, i = min((max(font.getlength(text[:i]), font.getlength(text[i:])), i)
                               for i in tier)
                if width <= MAX_CAPTION_PX:
                    return text[:i] + "\\N" + text[i:], px
    raise ValueError(f"Caption does not fit within two lines: {text}")


def resolve_ffmpeg(runtime_path):
    if runtime_path.is_file():
        cfg = read(runtime_path)
        if cfg.get("ffmpeg") and shutil.which(cfg["ffmpeg"]):
            return cfg["ffmpeg"]
    return shutil.which("ffmpeg") or "ffmpeg"


def write_ass(ass_path, timeline):
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {WIDTH}",
        f"PlayResY: {HEIGHT}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: SubJA,Noto Serif CJK JP,101,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,3,0,5,60,60,30,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for c in timeline:
        caption, px = fit_two_lines(c["ja"], 9.2)
        t0 = timestamp(c["a"])
        t1 = timestamp(c["b"])
        # transform_y = -0.66 in CapCut => y = 540 * (1 - (-0.66)) = 896
        lines.append(f"Dialogue: 1,{t0},{t1},SubJA,,0,0,0,,{{\\an5\\pos(960,896)\\fs{px}}}{caption}")
    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def render_name_card(dest_png, title):
    """Render a sharp @koiwa-isoganakute style manga nameplate card (off-white translucent + thin border + dark text)."""
    font = ImageFont.truetype(str(FONT), 42)
    bbox = font.getbbox(title)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 28, 16
    w, h = tw + pad_x * 2, th + pad_y * 2
    card = Image.new("RGBA", (w, h), (250, 248, 242, 214))
    draw = ImageDraw.Draw(card)
    draw.rectangle((0, 0, w - 1, h - 1), outline=(145, 142, 134, 210), width=2)
    draw.text((pad_x - bbox[0], pad_y - bbox[1]), title, font=font, fill=(26, 26, 26, 255))
    card.save(dest_png)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", type=Path)
    parser.add_argument("edited", type=Path)
    parser.add_argument("package", type=Path)
    parser.add_argument("--output", type=Path, help="Explicit output MP4 path")
    parser.add_argument("--out-dir", type=Path, help="Output directory when using --episode-num and --series-name")
    parser.add_argument("--episode-num", type=int, help="Natural episode number 1..100 (no zero padding)")
    parser.add_argument("--series-name", default="", help="Series/episode title placed after episode number")
    parser.add_argument("--keyframes", choices=("auto", "off"), default="auto")
    parser.add_argument("--keyframe-min-seconds", type=float, default=3.0)
    parser.add_argument("--keyframe-speed", type=float, default=1.35, help="Ken Burns motion multiplier (1.0 = old slow speed; >1 moves faster/further per shot)")
    parser.add_argument("--render-fps", type=int, default=50, help="Output video FPS (50 for ultra-smooth Ken Burns)")
    parser.add_argument("--runtime", type=Path, default=SCRIPTS.parent / "windows-runtime.json")
    args = parser.parse_args()

    if args.output:
        out_mp4 = args.output.resolve()
    elif args.out_dir and args.episode_num is not None and args.series_name.strip():
        out_mp4 = (args.out_dir / f"{int(args.episode_num)} {args.series_name.strip()}.mp4").resolve()
    else:
        parser.error("Provide either --output or (--out-dir + --episode-num + --series-name)")

    t_start = time.perf_counter()
    ff = resolve_ffmpeg(args.runtime)
    ep_dir = args.episode.resolve().parent
    edited = read(args.edited / "picture-edit.json")
    timeline = read(args.edited / "timeline.json")
    package = read(args.package)

    shots = edited["shots"]
    starts = [s["start"] for s in shots]
    ends = starts[1:] + [edited["frames"]]
    min_kf_frames = round(args.keyframe_min_seconds * FPS)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    # Write clean Japanese SRT alongside the MP4
    srt_lines = [
        f"{idx}\n{timestamp(c['a'], True)} --> {timestamp(c['b'], True)}\n{fit_two_lines(c['ja'], 9.2)[0].replace(chr(92)+'N', chr(10))}\n"
        for idx, c in enumerate(timeline, 1)
    ]
    out_srt = out_mp4.with_suffix(".ja.srt")
    out_srt.write_text("\n".join(srt_lines), encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix=".ffmpeg-render-", dir=out_mp4.parent) as tmp_str:
        tmp = Path(tmp_str)
        # 1. Render caption band PNG + write ASS subtitles + render manga-style character nameplate PNGs
        band = tmp / "band.png"
        im = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        ImageDraw.Draw(im).rectangle((0, 742, WIDTH - 1, 1054), fill=(19, 19, 23, 188))
        im.save(band)

        ass_path = tmp / "subs.ass"
        write_ass(ass_path, timeline)
        fonts_dir = tmp / "fonts"
        fonts_dir.mkdir()
        shutil.copy2(FONT, fonts_dir / FONT.name)

        label_cards = []
        for idx, (start_f, end_f, title) in enumerate(edited.get("labels", []), 1):
            card_png = tmp / f"label_{idx:02d}.png"
            render_name_card(card_png, title)
            label_cards.append((card_png, start_f / FPS, end_f / FPS))

        # 3. Render each shot clip with Ken Burns 3-point ease-out (or static if < min_kf_frames)
        clip_paths = []
        kf_idx = 0
        keyframed_clips = 0
        static_clips = 0
        render_fps = args.render_fps
        ease_power = round(2.2 * max(1.0, args.keyframe_speed) ** 0.5, 3)
        for i, (shot, a, b) in enumerate(zip(shots, starts, ends), 1):
            n_frames = b - a
            out_frames = round(n_frames * render_fps / FPS)
            img_path = (ep_dir / shot["image"]).resolve()
            clip_mp4 = tmp / f"shot_{i:02d}.mp4"
            if args.keyframes == "auto" and n_frames >= min_kf_frames:
                s0, s1, x0, x1, y0, y1 = scaled_preset(PRESETS[kf_idx % len(PRESETS)], args.keyframe_speed)
                kf_idx += 1
                keyframed_clips += 1
                denom = max(1, out_frames - 1)
                e_expr = f"(1-pow(1-min(1,on/{denom}),{ease_power}))"
                z_expr = f"{s0}+({s1-s0})*{e_expr}"
                x_expr = f"(iw-iw/zoom)*(0.5-({x0}+({x1-x0})*{e_expr}))"
                y_expr = f"(ih-ih/zoom)*(0.5+({y0}+({y1-y0})*{e_expr}))"
                vf = f"scale=7680:4320:flags=lanczos,zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={out_frames}:s={WIDTH}x{HEIGHT}:fps={render_fps},format=yuv420p"
            else:
                static_clips += 1
                vf = f"scale={WIDTH}:{HEIGHT}:flags=lanczos,fps={render_fps},loop=loop={out_frames-1}:size=1:start=0,format=yuv420p"

            subprocess.run(
                [ff, "-y", "-v", "error", "-i", str(img_path), "-vf", vf, "-frames:v", str(out_frames), "-c:v", "libx264", "-preset", "fast", "-crf", "16", str(clip_mp4)],
                check=True,
            )
            clip_paths.append(clip_mp4)

        concat_txt = tmp / "concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in clip_paths), encoding="utf-8")

        # 4. Subtitle band active intervals + composite band + character nameplate cards + ASS subtitles + audio
        regions = []
        for cue in timeline:
            sa, sb = cue["a"] / FPS, cue["b"] / FPS
            if regions and sa <= regions[-1][1] + 2 / FPS:
                regions[-1][1] = sb
            else:
                regions.append([sa, sb])
        enable_expr = "+".join(f"between(t,{sa:.3f},{sb:.3f})" for sa, sb in regions) or "0"

        dialogue_wav = Path(package["full_dialogue"])
        music_wav = Path(package["full_music"]) if package.get("full_music") else None

        ass_esc = ass_path.as_posix().replace(":", r"\:")
        fonts_esc = fonts_dir.as_posix().replace(":", r"\:")

        cmd = [ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-loop", "1", "-i", str(band), "-i", str(dialogue_wav)]
        audio_idx_d = 2
        next_idx = 3
        if music_wav and music_wav.is_file():
            cmd.extend(["-i", str(music_wav)])
            acomp = f"[{audio_idx_d}:a][{next_idx}:a]amix=inputs=2:duration=first:normalize=0[aout]"
            next_idx += 1
        else:
            acomp = f"[{audio_idx_d}:a]anull[aout]"

        filter_steps = [f"[0:v][1:v]overlay=0:0:shortest=1:enable='{enable_expr}'[vband]"]
        v_cur = "[vband]"
        for idx, (card_png, sa, sb) in enumerate(label_cards, 1):
            cmd.extend(["-loop", "1", "-i", str(card_png)])
            c_idx = next_idx
            next_idx += 1
            v_next = f"[vc{idx}]"
            filter_steps.append(f"{v_cur}[{c_idx}:v]overlay=56:48:shortest=1:enable='between(t,{sa:.3f},{sb:.3f})'{v_next}")
            v_cur = v_next
        filter_steps.append(f"{v_cur}ass='{ass_esc}':fontsdir='{fonts_esc}'[vout]")
        vcomp = ";".join(filter_steps)
        cmd.extend([
            "-filter_complex", f"{vcomp};{acomp}",
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart",
            str(out_mp4),
        ])
        subprocess.run(cmd, check=True)

    elapsed = round(time.perf_counter() - t_start, 3)
    print(json.dumps({
        "output": str(out_mp4),
        "srt": str(out_srt),
        "seconds": edited["seconds"],
        "stills": len(shots),
        "keyframed_clips": keyframed_clips,
        "static_clips": static_clips,
        "elapsed_seconds": elapsed,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
