"""Join rendered episodes ("1 Name.mp4", "2 Name.mp4", ...) into one final MP4 + merged Japanese SRT.

Episodes rendered by render_illustrated_ffmpeg.py share codec/size/fps/audio params, so the
concat demuxer joins them losslessly (stream copy). Use --reencode if inputs differ.

Usage:
  python -X utf8 scripts/concat_final.py --out-dir "<output folder>" --series-name "<Tên>" [--episodes 1-3]
"""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

SCRIPTS = Path(__file__).resolve().parent


def tool(runtime: Path, name: str) -> str:
    if runtime.is_file():
        value = json.loads(runtime.read_text(encoding="utf-8")).get(name)
        if value and shutil.which(value):
            return value
    return shutil.which(name) or name


def duration(ffprobe: str, path: Path) -> float:
    out = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    return float(out)


def parse_range(spec: str | None) -> set[int] | None:
    if not spec:
        return None
    nums: set[int] = set()
    for part in spec.split(","):
        a, _, b = part.strip().partition("-")
        nums.update(range(int(a), int(b or a) + 1))
    return nums


TS = re.compile(r"(\d+):(\d{2}):(\d{2}),(\d{3})")


def to_sec(m: re.Match) -> float:
    h, mi, s, ms = map(int, m.groups())
    return h * 3600 + mi * 60 + s + ms / 1000


def fmt(t: float) -> str:
    ms = max(0, round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", type=Path, required=True, help="Folder holding the rendered '<N> <Name>.mp4' episodes")
    ap.add_argument("--series-name", required=True)
    ap.add_argument("--episodes", help="Episode numbers to join, e.g. '1-3' or '1,2,5'. Default: all found")
    ap.add_argument("--output", type=Path, help="Final MP4 path. Default: '<out-dir>/<Name> - Final.mp4'")
    ap.add_argument("--reencode", action="store_true", help="Re-encode instead of stream copy")
    ap.add_argument("--runtime", type=Path, default=SCRIPTS.parent / "windows-runtime.json")
    args = ap.parse_args()

    name = args.series_name.strip()
    wanted = parse_range(args.episodes)
    pattern = re.compile(rf"^(\d+) {re.escape(name)}\.mp4$")
    episodes = sorted(
        (int(m.group(1)), p)
        for p in args.out_dir.iterdir()
        if (m := pattern.match(p.name)) and (wanted is None or int(m.group(1)) in wanted)
    )
    if not episodes:
        ap.error(f"No '<N> {name}.mp4' episodes found in {args.out_dir}")
    if wanted and (missing := sorted(wanted - {n for n, _ in episodes})):
        ap.error(f"Missing episodes: {missing}")

    ff, fp = tool(args.runtime, "ffmpeg"), tool(args.runtime, "ffprobe")
    out = (args.output or args.out_dir / f"{name} - Final.mp4").resolve()

    srt_blocks, offset, idx, chapters = [], 0.0, 1, []
    for num, mp4 in episodes:
        dur = duration(fp, mp4)
        chapters.append({"episode": num, "file": mp4.name, "start": round(offset, 3), "seconds": round(dur, 3)})
        srt = mp4.with_suffix(".ja.srt")
        if srt.is_file():
            for block in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip()):
                lines = block.splitlines()
                if len(lines) < 2 or "-->" not in lines[1]:
                    continue
                ma, mb = list(TS.finditer(lines[1]))[:2]
                ta, tb = to_sec(ma) + offset, to_sec(mb) + offset
                srt_blocks.append(f"{idx}\n{fmt(ta)} --> {fmt(tb)}\n" + "\n".join(lines[2:]))
                idx += 1
        offset += dur

    with tempfile.TemporaryDirectory(prefix=".concat-", dir=out.parent) as tmp:
        lst = Path(tmp) / "list.txt"
        lst.write_text("\n".join(f"file '{p.resolve().as_posix()}'" for _, p in episodes), encoding="utf-8")
        codec = (["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
                 if args.reencode else ["-c", "copy"])
        subprocess.run([ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), *codec, "-movflags", "+faststart", str(out)], check=True)

    out_srt = out.with_suffix(".ja.srt")
    out_srt.write_text("\n\n".join(srt_blocks) + "\n", encoding="utf-8")
    final_dur = duration(fp, out)
    print(json.dumps({
        "output": str(out),
        "srt": str(out_srt),
        "episodes": chapters,
        "expected_seconds": round(offset, 3),
        "final_seconds": round(final_dur, 3),
        "duration_ok": abs(final_dur - offset) < 0.5,
    }, ensure_ascii=False, indent=2))
    return 0 if abs(final_dur - offset) < 0.5 else 1


if __name__ == "__main__":
    raise SystemExit(main())
