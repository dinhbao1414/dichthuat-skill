"""Build a native CapCut draft from reviewed 16:9 stills and editable audio."""

import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
import uuid
import wave

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageStat

from film_picture import timestamp
from illustrated_timeline import FPS, read, write

WIDTH, HEIGHT = 1920, 1080
FRAME_US = 40_000
FONT = Path(__file__).resolve().parents[1] / "assets/fonts/NotoSerifCJKjp-Bold.otf"
ASSET_DIR = Path("Resources") / "Illustrated"
SUBS = {
    "ja": ("Phụ đề Nhật", 9.2, -0.66, (1.0, 1.0, 1.0)),
}


def fit(text, lang, size):
    if lang == "vi":
        words = text.split()
        splits = [
            (" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))
        ]
    else:
        splits = [
            (text[:i], text[i:])
            for i in range(1, len(text))
            if text[i] not in "、。！？ーっゃゅょ」…" and text[i - 1] not in "「（"
        ]
    for step in range(round((size - 4) / 0.2) + 1):
        point = round(size - step * 0.2, 1)
        font = ImageFont.truetype(str(FONT), round(point * 11))
        if font.getlength(text) <= 1640:
            return text, point
        if splits:
            first, second = min(splits, key=lambda pair: max(map(font.getlength, pair)))
            if max(font.getlength(first), font.getlength(second)) <= 1640:
                return first + "\n" + second, point
    raise ValueError(f"Caption does not fit within two lines: {text}")


def bottom_border_fraction(photo):
    """Find a blank lower-edge band so CapCut can crop it with an editable transform."""
    probe = photo.convert("L").resize((160, 100))
    blank = 0
    for y in range(99, 78, -1):
        row = ImageStat.Stat(probe.crop((8, y, 152, y + 1)))
        if row.stddev[0] > 4 or 10 < row.mean[0] < 235:
            break
        blank += 1
    return (blank + 2) / 100 if blank >= 5 else 0


def build(args):
    manifest = read(args.episode)
    edited = read(args.edited / "picture-edit.json")
    timeline = read(args.edited / "timeline.json")
    package = read(args.package)
    base = args.episode.parent.resolve()
    total = edited["frames"] * FRAME_US
    expected_voices = [
        (str(c["id"]), c["role"], c["a"] * FRAME_US, round(c["samples"] / 24_000 * 1e6))
        for c in timeline
        if c["samples"]
    ]
    actual_voices = [
        (str(c["id"]), c["role"], c["start_us"], c["duration_us"])
        for c in package["dialogue"]
    ]
    if (
        not package["dialogue_reconstruction_exact"]
        or expected_voices != actual_voices
        or round(package["seconds"] * 1e6) != total
        or [str(c["id"]) for c in timeline] != [str(c["id"]) for c in manifest["lines"]]
    ):
        raise ValueError("Audio, edited cue timings and episode manifest differ")
    shots = [
        (s["start"] * FRAME_US, (base / s["image"]).resolve()) for s in edited["shots"]
    ]
    starts, photos_at = zip(*shots)
    ends = starts[1:] + (total,)
    if starts[0] != 0 or any(a >= b for a, b in zip(starts, ends)):
        raise ValueError("Picture track must cover the edit without gaps")
    edit = read(args.edit) if args.edit else {}
    crop_overrides = edit.get("bottom_crop_overrides", {})
    assets, info, bottom_borders = {}, {}, {}
    for number, original in enumerate(dict.fromkeys(photos_at), 1):
        if not original.is_relative_to(base):
            raise ValueError(f"Image must be inside the episode folder: {original}")
        with Image.open(original) as photo:
            if photo.format not in {"PNG", "JPEG", "WEBP"} or photo.n_frames != 1:
                raise ValueError(f"Expected a still image: {original}")
            w, h = photo.size
            crop = float(crop_overrides.get(original.stem.removeprefix("scene-"), 0))
            if not 0 <= crop <= 0.3:
                raise ValueError(f"Invalid bottom crop: {original}")
            bottom_borders[original] = max(bottom_border_fraction(photo), crop)
        if abs(w / h / (WIDTH / HEIGHT) - 1) > 0.04:
            raise ValueError(f"Image has the wrong aspect ratio: {original}")
        key = ASSET_DIR / "images" / f"{number:03}-{original.name}"
        assets[key] = original
        info[original] = (key, w, h)
    font_key = ASSET_DIR / "fonts" / FONT.name
    assets[font_key] = FONT
    audio_keys = {}
    for category in ("dialogue", "music"):
        previous_end = 0
        for number, clip in enumerate(package[category], 1):
            path = Path(clip["file"]).resolve()
            with wave.open(str(path), "rb") as audio:
                actual_duration = round(audio.getnframes() * 1e6 / audio.getframerate())
            start, duration = clip["start_us"], clip["duration_us"]
            if (
                start < 0
                or duration <= 0
                or abs(duration - actual_duration) > 50
                or start + duration > total + 1
                or (category == "music" and start < previous_end)
            ):
                raise ValueError(f"Invalid audio timing: {path}")
            previous_end = start + duration
            key = ASSET_DIR / category / f"{number:03}-{path.name}"
            assets[key] = path
            audio_keys[category, number] = key
    if sum(
        cue["b"] > cue["a"] >= 0 and cue["b"] * FRAME_US <= total for cue in timeline
    ) != len(timeline):
        raise ValueError("A subtitle is outside the timeline")
    fitted = {
        (str(c["id"]), lang): fit(c[lang], lang, values[1])
        for c in timeline
        for lang, values in SUBS.items()
    }
    report = dict(
        canvas=[WIDTH, HEIGHT],
        fps=FPS,
        duration_seconds=total / 1e6,
        stills=len(info),
        picture_clips=len(shots),
        voice_clips=len(package["dialogue"]),
        music_clips=len(package["music"]),
        cues_per_language=len(timeline),
        silence_cuts=edited["cuts_seconds"],
        gap_review_seconds=edited["gap_review_seconds"],
        crop_blank_bottom={p.name: v for p, v in bottom_borders.items() if v},
        ui_review="pending",
    )
    if args.check_only:
        return report

    root, name = args.draft_root.resolve(), args.project_name
    dest = root / name
    index = root / "root_meta_info.json"
    index_bytes = index.read_bytes()
    registry = json.loads(index_bytes.decode("utf-8-sig"))
    if dest.exists() or any(
        e.get("draft_name") == name for e in registry["all_draft_store"]
    ):
        raise FileExistsError(dest)
    sys.path.insert(0, str(args.capcut_mate.resolve()))
    import src.pyJianYingDraft as d
    from src.pyJianYingDraft.draft_folder import DraftFolder
    from src.pyJianYingDraft.time_util import trange

    deliverables = args.output.resolve()
    deliverables.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix=".illustrated-stage-", dir=root) as tmp:
        band = Path(tmp) / "caption-band-16x9.png"
        image = Image.new("RGBA", (WIDTH, HEIGHT))
        ImageDraw.Draw(image).rectangle(
            (0, 742, WIDTH - 1, 1054), fill=(19, 19, 23, 188)
        )
        image.save(band)
        band_key = ASSET_DIR / "images" / band.name
        assets[band_key] = band
        project = DraftFolder(tmp).create_draft(
            name, WIDTH, HEIGHT, FPS, maintrack_adsorb=False
        )
        creation_root = Path(tmp) / name
        tid = str(uuid.uuid4()).upper()
        project.content.update(id=tid, name=name, new_version="187.0.0")
        project.content["platform"].update(os="windows", app_source="cc")
        project.content["last_modified_platform"] = dict(project.content["platform"])
        project.add_track(d.TrackType.video, "Tranh theo cảnh")
        project.add_track(d.TrackType.video, "Nền phụ đề", relative_index=1)
        for role in dict.fromkeys(c["role"] for c in package["dialogue"]):
            project.add_track(d.TrackType.audio, "Thoại · " + role)
        if package["music"]:
            project.add_track(d.TrackType.audio, "Nhạc nền")
        for order, (title, _, _, _) in enumerate(SUBS.values(), 1):
            project.add_track(d.TrackType.text, title, relative_index=order)
        if edited["labels"]:
            project.add_track(
                d.TrackType.text, "Tên nhân vật", relative_index=len(SUBS) + 1
            )
        photos = {
            code: d.VideoMaterial(
                str(assets[key]), width=w, height=h, material_type="photo"
            )
            for code, (key, w, h) in info.items()
        }
        PRESETS = (
            # (scale_start, scale_end, x_start, x_end, y_start, y_end)
            (1.00, 1.05, 0.0, 0.0, 0.0, 0.0),         # zoom_in
            (1.07, 1.01, 0.025, -0.015, 0.0, 0.0),    # zoom_out_pan_left
            (1.06, 1.06, 0.0, 0.0, -0.025, 0.025),    # pan_up
            (1.06, 1.06, -0.03, 0.03, 0.0, 0.0),      # pan_lr
            (1.01, 1.06, -0.015, 0.02, 0.0, 0.0),     # zoom_in_pan_right
        )
        min_kf_us = round(args.keyframe_min_seconds * 1_000_000)
        kf_idx = 0
        keyframed_clips = 0
        static_clips = 0
        for code, start, end in zip(photos_at, starts, ends):
            _, w, h = info[code]
            q = (w / h) / (WIDTH / HEIGHT)
            offset = bottom_borders[code]
            scale = max(q, 1 / q) / (1 - offset)
            dur = end - start
            base_y = -scale * offset
            seg = d.VideoSegment(
                photos[code],
                trange(start, dur),
                clip_settings=d.ClipSettings(
                    scale_x=scale, scale_y=scale, transform_y=base_y
                ),
            )
            if args.keyframes == "auto" and dur >= min_kf_us:
                s0, s1, x0, x1, y0, y1 = PRESETS[kf_idx % len(PRESETS)]
                kf_idx += 1
                mid = round(dur * 0.35)
                ease = 0.65
                sm = s0 + (s1 - s0) * ease
                xm = x0 + (x1 - x0) * ease
                ym = y0 + (y1 - y0) * ease
                for t_off, sv in ((0, s0), (mid, sm), (dur, s1)):
                    seg.add_keyframe(d.KeyframeProperty.uniform_scale, t_off, round(scale * sv, 4))
                if x0 or x1:
                    for t_off, xv in ((0, x0), (mid, xm), (dur, x1)):
                        seg.add_keyframe(d.KeyframeProperty.position_x, t_off, round(xv, 4))
                if y0 or y1 or offset:
                    for t_off, yv in ((0, y0), (mid, ym), (dur, y1)):
                        seg.add_keyframe(d.KeyframeProperty.position_y, t_off, round(base_y + yv, 4))
                keyframed_clips += 1
            else:
                static_clips += 1
            project.add_segment(seg, "Tranh theo cảnh")
        report["keyframed_clips"] = keyframed_clips
        report["static_clips"] = static_clips
        shade = d.VideoMaterial(
            str(band), width=WIDTH, height=HEIGHT, material_type="photo"
        )
        regions = []
        for cue in timeline:
            start, end = cue["a"] * FRAME_US, cue["b"] * FRAME_US
            if regions and start <= regions[-1][1] + 2 * FRAME_US:
                regions[-1][1] = end
            else:
                regions.append([start, end])
            for lang, (title, _, y, color) in SUBS.items():
                caption, size = fitted[str(cue["id"]), lang]
                project.add_segment(
                    d.TextSegment(
                        caption,
                        trange(start, end - start),
                        style=d.TextStyle(
                            size=size,
                            align=1,
                            bold=True,
                            color=color,
                            auto_wrapping=False,
                            max_line_width=0.88,
                        ),
                        clip_settings=d.ClipSettings(transform_y=y),
                    ),
                    title,
                )
        for start, end in regions:
            project.add_segment(
                d.VideoSegment(shade, trange(start, end - start)), "Nền phụ đề"
            )
        for start, end, title in edited["labels"]:
            if not 0 <= start < end <= edited["frames"]:
                raise ValueError("Label outside edited timeline")
            project.add_segment(
                d.TextSegment(
                    title,
                    trange(start * FRAME_US, (end - start) * FRAME_US),
                    style=d.TextStyle(
                        size=5.8,
                        align=1,
                        bold=True,
                        color=(0.10, 0.10, 0.10),
                    ),
                    clip_settings=d.ClipSettings(transform_x=-0.76, transform_y=0.78),
                    background=d.TextBackground(
                        color="#FAF8F2",
                        style=1,
                        alpha=0.84,
                        round_radius=0.0,
                        height=0.28,
                        width=0.22,
                    ),
                ),
                "Tên nhân vật",
            )
        for category in ("dialogue", "music"):
            for number, row in enumerate(package[category], 1):
                key = audio_keys[category, number]
                path = creation_root / key
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(assets[key], path)
                audio = d.AudioMaterial(str(path), duration=row["duration_us"])
                audio.duration = row["duration_us"]
                t = trange(row["start_us"], row["duration_us"])
                track = "Nhạc nền" if category == "music" else "Thoại · " + row["role"]
                project.add_segment(d.AudioSegment(audio, t), track)
        project.save()
        content = read(creation_root / "draft_content.json")
        if content["duration"] != total:
            raise ValueError(
                "Native draft duration differs from edited picture duration"
            )
        new_paths = {
            path.resolve(): str((dest / key).as_posix()) for key, path in assets.items()
        }
        new_paths.update(
            {
                (creation_root / key).resolve(): (dest / key).as_posix()
                for key in audio_keys.values()
            }
        )
        for mat in content["materials"]["videos"] + content["materials"]["audios"]:
            mat["path"] = new_paths[Path(mat["path"]).resolve()]
        final_font = (dest / font_key).as_posix()
        for mat in content["materials"]["texts"]:
            mat.update(
                font_path=final_font,
                font_name="Noto Serif CJK JP",
                font_id="",
                fonts=[],
            )
            body = json.loads(mat["content"])
            for st in body.get("styles", []):
                st["font"] = {"id": "", "path": final_font}
            mat["content"] = json.dumps(body, ensure_ascii=False)
        for key, src in assets.items():
            target = creation_root / key
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                shutil.copy2(src, target)
        mirror = creation_root / "Timelines" / tid
        mirror.mkdir(parents=True)
        for file in ("draft_content.json", "draft_info.json"):
            write(creation_root / file, content)
            shutil.copy2(creation_root / file, mirror / file)
        now = time.time_ns() // 1000
        write(
            creation_root / "Timelines/project.json",
            dict(
                config=dict(
                    color_space=-1,
                    mixed_track_mode_on=False,
                    render_index_track_mode_on=False,
                    use_float_render=False,
                ),
                create_time=now,
                id=str(uuid.uuid4()).upper(),
                main_timeline_id=tid,
                update_time=now,
                version=0,
                timelines=[
                    dict(
                        create_time=now,
                        id=tid,
                        is_marked_delete=False,
                        name="Timeline 01",
                        update_time=now,
                    )
                ],
            ),
        )
        cover_code = photos_at[-1]
        with Image.open(assets[info[cover_code][0]]) as im:
            ImageOps.fit(im.convert("RGB"), (480, 270)).save(
                creation_root / "draft_cover.jpg", quality=90
            )
        common = dict(
            draft_id=str(uuid.uuid4()).upper(),
            draft_name=name,
            draft_fold_path=dest.as_posix(),
            draft_root_path=root.as_posix(),
            draft_cover=(dest / "draft_cover.jpg").as_posix(),
            tm_duration=total,
            tm_draft_create=now,
            tm_draft_modified=now,
        )
        meta = read(creation_root / "draft_meta_info.json")
        meta.update(common)
        write(creation_root / "draft_meta_info.json", meta)
        entry = dict(
            common,
            draft_json_file=(dest / "draft_content.json").as_posix(),
            cloud_draft_cover=False,
            cloud_draft_sync=False,
            draft_new_version="187.0.0",
            draft_timeline_materials_size=(creation_root / "draft_content.json")
            .stat()
            .st_size,
            draft_type="",
            streaming_edit_draft_ready=True,
            tm_draft_removed=0,
            tm_draft_cloud_entry_id=-1,
            tm_draft_cloud_completed="",
            tm_draft_cloud_modified=now,
        )
        registry["all_draft_store"].append(entry)
        registry["draft_ids"] = max(
            int(registry.get("draft_ids", 0)) + 1, len(registry["all_draft_store"])
        )
        validate_native(content, creation_root, dest, timeline, package, report)
        lock = root / ".illustrated-draft.lock"
        lock.touch(exist_ok=False)
        try:
            if index.read_bytes() != index_bytes or dest.exists():
                raise RuntimeError(
                    "CapCut index changed while staging. Retry after it is idle."
                )
            with (deliverables / "root_meta_info.before.json").open("xb") as backup:
                backup.write(index_bytes)
            incoming = Path(tmp) / "root_meta_info.json"
            write(incoming, registry)
            creation_root.rename(dest)
            try:
                incoming.replace(index)
            except OSError:
                dest.rename(creation_root)
                raise
        finally:
            lock.unlink(missing_ok=True)
    for language in SUBS:
        srt = [
            f"{i}\n{timestamp(c['a'], True)} --> {timestamp(c['b'], True)}\n{fitted[str(c['id']), language][0]}\n"
            for i, c in enumerate(timeline, 1)
        ]
        (deliverables / f"{name}.{language}.srt").write_text(
            "\n".join(srt), encoding="utf-8"
        )
    report["project"] = str(dest)
    report["elapsed_seconds"] = round(time.perf_counter() - args.started, 3)
    write(deliverables / "timeline-qa.json", report)
    return report


def validate_native(content, staged, dest, cues, package, report):
    materials = content["materials"]
    for material in materials["videos"] + materials["audios"] + materials["texts"]:
        for key in ("path", "font_path"):
            if material.get(key):
                path = Path(material[key]).relative_to(dest)
                if not (staged / path).is_file():
                    raise FileNotFoundError(path)
    expected = {
        "Tranh theo cảnh": report["picture_clips"],
        **{values[0]: len(cues) for values in SUBS.values()},
    }
    expected.update(
        {
            "Thoại · " + role: count
            for role, count in Counter(
                row["role"] for row in package["dialogue"]
            ).items()
        }
    )
    if package["music"]:
        expected["Nhạc nền"] = len(package["music"])
    tracks = {track["name"]: track["segments"] for track in content["tracks"]}
    for name, count in expected.items():
        if len(tracks[name]) != count:
            raise ValueError(f"Native segments missing from {name}")
    for language, (name, *_) in SUBS.items():
        ranges = [segment["target_timerange"] for segment in tracks[name]]
        if ranges != [
            {"start": c["a"] * FRAME_US, "duration": (c["b"] - c["a"]) * FRAME_US}
            for c in cues
        ]:
            raise ValueError(f"Native {language} caption timings differ")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", type=Path)
    parser.add_argument("edited", type=Path)
    parser.add_argument("package", type=Path)
    parser.add_argument("--edit", type=Path, help="Reviewed crop overrides")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--project-name")
    parser.add_argument("--draft-root", type=Path)
    parser.add_argument("--capcut-mate", type=Path)
    parser.add_argument("--keyframes", choices=("auto", "off"), default="auto")
    parser.add_argument("--keyframe-min-seconds", type=float, default=3.0)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if not args.check_only:
        if not all((args.output, args.project_name, args.draft_root, args.capcut_mate)):
            parser.error(
                "Specify output, project name, draft root and capcut-mate source path"
            )
        if (
            args.project_name in {".", ".."}
            or args.project_name.endswith((" ", "."))
            or any(ch in args.project_name for ch in '<>:"/\\|?*')
            or not args.project_name.strip()
        ):
            parser.error("Invalid project folder name")
    args.started = time.perf_counter()
    print(json.dumps(build(args), ensure_ascii=False))


if __name__ == "__main__":
    main()
