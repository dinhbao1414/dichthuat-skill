"""Synthesize Japanese role dialogue via DG ElevenLabs REST API into a 24 kHz mono dry timeline."""

import argparse
from array import array
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from film_picture import plain
from film_voice import pcm
from validate_srt import parse_srt

FRAME = 960


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api_json(base_url, api_key, method, path, payload=None, timeout=30):
    headers = {"X-API-Key": api_key}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"{base_url.rstrip('/')}{path}", data=data, headers=headers, method=method)
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} on {path}: {body}") from exc


def download_bytes(base_url, api_key, path, timeout=30):
    req = urllib.request.Request(f"{base_url.rstrip('/')}{path}", headers={"X-API-Key": api_key})
    with OPENER.open(req, timeout=timeout) as resp:
        return resp.read()


def resolve_ffmpeg(runtime_path):
    if runtime_path.is_file():
        cfg = json.loads(runtime_path.read_text(encoding="utf-8-sig"))
        if cfg.get("ffmpeg") and shutil.which(cfg["ffmpeg"]):
            return cfg["ffmpeg"]
    return shutil.which("ffmpeg") or "ffmpeg"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", type=Path, help="Path to episode.json")
    parser.add_argument("output", type=Path, help="Output dry directory (writes Dialogue.wav & timeline.json)")
    parser.add_argument("--voice-map", type=Path, required=True, help="JSON mapping role -> {voice_id, stability?, similarity?}")
    parser.add_argument("--base-url", default=os.environ.get("ELEVENLABS_DG_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--api-key", default=os.environ.get("ELEVENLABS_DG_API_KEY", ""))
    parser.add_argument("--model-id", default="Eleven v4")
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--runtime", type=Path, default=SCRIPTS.parent / "windows-runtime.json")
    args = parser.parse_args()

    if not args.api_key:
        raise SystemExit("Provide --api-key or set ELEVENLABS_DG_API_KEY")

    ep_dir = args.episode.resolve().parent
    episode = json.loads(args.episode.read_text(encoding="utf-8-sig"))
    voice_map = json.loads(args.voice_map.read_text(encoding="utf-8-sig"))
    source = parse_srt(ep_dir / episode["source_srt"])
    rows = episode["lines"]
    if len(rows) != len(source):
        raise ValueError(f"Line count ({len(rows)}) != source SRT cues ({len(source)})")

    ffmpeg = resolve_ffmpeg(args.runtime)
    role_items = {}
    for row in rows:
        role = row["role"]
        if role is not None:
            if role not in voice_map:
                raise KeyError(f"Role '{role}' missing from voice map {args.voice_map}")
            role_items.setdefault(role, []).append(row)

    tasks = {}
    for role, items in role_items.items():
        cfg = voice_map[role]
        payload = {
            "chunks": [item.get("reading") or item["ja"] for item in items],
            "voice_id": cfg["voice_id"],
            "model_id": args.model_id,
            "language": "ja",
            "stability": cfg.get("stability", 0.5),
            "similarity": cfg.get("similarity", 0.8),
            "keep_chunk_files": True,
            "export_srt": False,
            "delete_temp": False,
            "thread_count": args.threads,
            "output_base": f"{ep_dir.name}_{role}",
            "async": True,
        }
        resp = api_json(args.base_url, args.api_key, "POST", "/api/v1/tasks", payload=payload)
        tasks[role] = resp["task_id"]

    results = {}
    while len(results) < len(tasks):
        for role, tid in tasks.items():
            if role in results:
                continue
            st = api_json(args.base_url, args.api_key, "GET", f"/api/v1/tasks/{tid}")
            status = st.get("status")
            if status == "completed":
                results[role] = st
            elif status in ("failed", "cancelled"):
                raise RuntimeError(f"[{role}] Task {tid} {status}: {st.get('error')}")
        if len(results) < len(tasks):
            time.sleep(3)

    chunks_dir = args.output.resolve() / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    line_pcm = {}
    for role, items in role_items.items():
        tid = tasks[role]
        api_chunks = results[role].get("chunks", [])
        if len(api_chunks) != len(items):
            raise RuntimeError(f"{role}: expected {len(items)} chunks, got {len(api_chunks)}")
        for item, chunk in zip(items, api_chunks):
            raw_path = chunks_dir / f"raw-{str(item['id']).zfill(3)}-{role}.wav"
            wav24_path = chunks_dir / f"line-{str(item['id']).zfill(3)}-{role}.wav"
            raw_path.write_bytes(download_bytes(args.base_url, args.api_key, f"/api/v1/tasks/{tid}/chunks/{chunk['index']}"))
            subprocess.run(
                [ffmpeg, "-y", "-v", "error", "-i", str(raw_path), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(wav24_path)],
                check=True,
            )
            raw_path.unlink(missing_ok=True)
            line_pcm[str(item["id"])] = pcm(wav24_path.read_bytes())

    cues = []
    last = current = 0
    voice = array("h")
    for row, c in zip(rows, source):
        oa, ob = round(c.start / 40), round(c.end / 40)
        if oa < last or ob <= oa:
            raise ValueError(f"Overlapping or sub-frame cue {c.ident}")
        role = row["role"]
        data = line_pcm.get(str(c.ident), array("h"))
        start = current + oa - last
        hold = float(row.get("min_seconds", 0))
        end = start + max(ob - oa, math.ceil((len(data) + FRAME) / FRAME), math.ceil(hold * 25))
        cues.append(dict(id=c.ident, ja=plain(row["ja"]), vi=plain(row["vi"]), role=role, a=start, b=end, oa=oa, ob=ob, samples=len(data)))
        voice.extend(array("h", [0]) * (start * FRAME - len(voice)))
        voice.extend(data)
        last, current = ob, end

    source_end = round(episode.get("source_seconds", source[-1].end / 1000) * 25)
    total = current + source_end - last
    voice.extend(array("h", [0]) * (total * FRAME - len(voice)))
    peak = max(map(abs, voice), default=0)
    if peak:
        gain = min(1.45, 28507 / peak)
        voice = array("h", (round(v * gain) for v in voice))

    out_dir = args.output.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_dir / "Dialogue.wav"), "wb") as w:
        w.setparams((1, 2, 24_000, 0, "NONE", "not compressed"))
        w.writeframes(voice.tobytes())
    (out_dir / "timeline.json").write_text(json.dumps(cues, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(out_dir), "cues": len(cues), "frames": total, "seconds": round(total / 25, 3)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
