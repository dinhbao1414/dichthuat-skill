"""Read source episodes once: hard subtitles (OCR), speech (ASR) and one small contact sheet.

Usage:
  python -X utf8 scripts/ingest_source.py --src <folder with the videos> --work <work> --episodes 1-3

Per episode, <work>/TapNN gets cues.json (numbered cues), sheet.jpg (one frame per
source shot, stamped with its second), asr.json and ocr.json. Only the numbered cue
list is printed: "<cue> <start second> <text>". A leading ~ marks speech heard by ASR
with no subtitle on screen (check it, ASR guesses). Finished episodes are reused.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

VIDEO = {".mp4", ".mkv", ".mov", ".webm", ".m4v"}
HAN = re.compile(r"[一-鿿]")
FPS = 2                 # sampled frames per second
BAND = 0.029            # half height of the subtitle band


def number_list(text):
    out = []
    for part in text.split(","):
        a, _, b = part.partition("-")
        out += range(int(a), int(b or a) + 1)
    return out


def find_sources(src):
    """Map episode number -> video, using the last number in each file name."""
    found = {}
    for path in sorted(p for p in src.iterdir() if p.suffix.lower() in VIDEO):
        digits = re.findall(r"\d+", path.stem)
        if digits:
            n = int(digits[-1])
            if n in found:
                raise SystemExit(f"Two videos look like episode {n}: {found[n].name} / {path.name}")
            found[n] = path
    return found


def subtitle_band(ocr, height):
    """The band whose text changes most often is the subtitle line."""
    best = (0, 0.67)
    for step in range(40, 97):
        mid = step / 100
        texts = {i["text"] for f in ocr for i in f["items"]
                 if abs(i["y"] / height - mid) <= BAND and len(HAN.findall(i["text"])) >= 2}
        best = max(best, (len(texts), mid), key=lambda x: x[0])
    ys = sorted(i["y"] / height for f in ocr for i in f["items"]
                if abs(i["y"] / height - best[1]) <= BAND and HAN.search(i["text"]))
    return ys[len(ys) // 2] if ys else best[1]


def build_cues(ocr, asr, height):
    mid = subtitle_band(ocr, height)
    seen = Counter(t for f in ocr for t in {i["text"] for i in f["items"]})
    fixed = {t for t, n in seen.items() if n > max(20, 0.25 * len(ocr))}   # watermarks, notices
    cues = []
    for frame in ocr:
        t = frame["t"]
        text = "".join(i["text"] for i in frame["items"]
                       if abs(i["y"] / height - mid) <= BAND and HAN.search(i["text"]) and i["text"] not in fixed)
        if not text:
            continue
        last = cues[-1] if cues else None
        same = last and (text == last["zh"] or len(text) > 2 and (text in last["zh"] or last["zh"] in text))
        if same and t - last["b"] <= 0.6:
            last["b"] = t + 1 / FPS
            last["zh"] = max(last["zh"], text, key=len)
        else:
            cues.append({"a": t, "b": t + 1 / FPS, "zh": text})
    for s in asr:
        covered = sum(max(0, min(s["b"], c["b"]) - max(s["a"], c["a"])) for c in cues)
        misheard = any(abs(c["a"] - s["a"]) < 4 and SequenceMatcher(None, c["zh"], s["text"]).ratio() > 0.45 for c in cues)
        if HAN.search(s["text"]) and covered < 0.2 * (s["b"] - s["a"]) and not misheard:
            cues.append({"a": s["a"], "b": s["b"], "zh": s["text"], "asr": True})
    cues.sort(key=lambda c: c["a"])
    for a, b in zip(cues, cues[1:]):
        a["b"] = min(a["b"], b["a"])
    cues = [c for c in cues if c["b"] - c["a"] >= 0.2]
    return [{"id": i, **c} for i, c in enumerate(cues, 1)]


def contact_sheet(frames, out, limit=32, cols=8, width=170):
    """One frame per detected source shot, at most `limit`, stamped with its second."""
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    small = [Image.open(f).convert("RGB").resize((24, 40)) for f in frames]
    diff = [0] + [sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) for a, b in zip(small, small[1:])]
    cuts = sorted(sorted((i for i in range(1, len(diff)) if diff[i] > 45), key=lambda i: -diff[i])[:limit - 1])
    picks = [min(i + 1, len(frames) - 1) for i in [0, *cuts]]
    first = Image.open(frames[0])
    height = round(width * first.height / first.width)
    sheet = Image.new("RGB", (cols * width, -(-len(picks) // cols) * height))
    for k, i in enumerate(picks):
        x, y = k % cols * width, k // cols * height
        sheet.paste(Image.open(frames[i]).convert("RGB").resize((width, height)), (x, y))
        pen = ImageDraw.Draw(sheet)
        pen.rectangle((x, y, x + 44, y + 13), fill="black")
        pen.text((x + 3, y + 1), f"{i / FPS:g}s", fill="yellow")
    sheet.save(out, quality=82)


def ingest(video, work):
    """Slow part, run in its own process."""
    work.mkdir(parents=True, exist_ok=True)
    frames = work / "frames"
    frames.mkdir(exist_ok=True)
    wav = work / "source-audio-16k.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-ac", "1", "-ar", "16000", str(wav),
                    "-vf", f"fps={FPS},scale=540:-2", str(frames / "f%04d.jpg")], check=True)
    from faster_whisper import WhisperModel
    segments, _ = WhisperModel("small", device="cpu", compute_type="int8").transcribe(
        str(wav), language="zh", beam_size=1, vad_filter=True)
    asr = [{"a": round(s.start, 2), "b": round(s.end, 2), "text": s.text.strip()} for s in segments]
    (work / "asr.json").write_text(json.dumps(asr, ensure_ascii=False), encoding="utf-8")
    from rapidocr_onnxruntime import RapidOCR
    engine, ocr = RapidOCR(), []
    for i, f in enumerate(sorted(frames.glob("f*.jpg"))):
        rows, _ = engine(str(f))
        ocr.append({"t": i / FPS, "items": [
            {"text": t, "y": round(sum(p[1] for p in box) / 4)} for box, t, c in rows or [] if float(c) > 0.6]})
    (work / "ocr.json").write_text(json.dumps(ocr, ensure_ascii=False), encoding="utf-8")


def finish(work, video):
    from PIL import Image
    frames = sorted((work / "frames").glob("f*.jpg"))
    ocr = json.loads((work / "ocr.json").read_text(encoding="utf-8"))
    asr = json.loads((work / "asr.json").read_text(encoding="utf-8"))
    with Image.open(frames[0]) as first:
        height = first.height
    cues = build_cues(ocr, asr, height)
    contact_sheet(frames, work / "sheet.jpg")
    seconds = float(subprocess.run(
        [shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True).stdout.strip())
    (work / "cues.json").write_text(json.dumps(
        {"video": str(video), "seconds": round(seconds, 2), "cues": cues}, ensure_ascii=False, indent=0),
        encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--episodes", required=True, help="e.g. 1-3 or 1,4")
    ap.add_argument("--parallel", type=int, default=2)
    ap.add_argument("--one", type=int, help=argparse.SUPPRESS)
    args = ap.parse_args()
    sources = find_sources(args.src)
    if args.one:
        ingest(sources[args.one], args.work / f"Tap{args.one:02d}")
        return 0
    wanted = number_list(args.episodes)
    if missing := [n for n in wanted if n not in sources]:
        raise SystemExit(f"No video for episodes {missing} in {args.src}")

    def run(n):
        d = args.work / f"Tap{n:02d}"
        if (d / "cues.json").is_file():
            return n, 0, ""
        if not (d / "ocr.json").is_file():
            p = subprocess.run([sys.executable, "-X", "utf8", __file__, "--src", str(args.src), "--work",
                                str(args.work), "--episodes", str(n), "--one", str(n)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            if p.returncode:
                return n, p.returncode, "\n".join(p.stderr.strip().splitlines()[-5:])
        finish(d, sources[n])
        return n, 0, ""

    failed = 0
    with ThreadPoolExecutor(args.parallel) as pool:
        for n, code, err in pool.map(run, wanted):
            if code:
                failed = 1
                print(f"## Tap{n:02d} FAILED\n{err}")
                continue
            data = json.loads((args.work / f"Tap{n:02d}" / "cues.json").read_text(encoding="utf-8"))
            print(f"## Tap{n:02d} {data['seconds']:g}s")
            for c in data["cues"]:
                print(f"{c['id']} {c['a']:g} {'~' if c.get('asr') else ''}{c['zh']}")
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
