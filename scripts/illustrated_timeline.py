"""Inspect and apply reviewed silence cuts on a 25 fps illustrated timeline."""

import argparse
import json
from pathlib import Path
import re
import wave

from film_picture import warp

FPS = 25
SAMPLES_PER_FRAME = 960


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, data):
    Path(path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def ripple(frame, cuts):
    return frame - sum(max(0, min(frame, end) - start) for start, end in cuts)


def source_to_edit(seconds, cues, cuts):
    return ripple(warp(round(seconds * FPS), cues), cuts)


def inspect(cues, total):
    voiced = [
        (c["a"], c["a"] + c["samples"] / SAMPLES_PER_FRAME)
        for c in cues
        if c["samples"]
    ]
    edges = [(0, 0), *voiced, (total, total)]
    return [
        [round(previous / FPS, 3), round(following / FPS, 3)]
        for (_, previous), (following, _) in zip(edges, edges[1:])
        if following - previous >= 3 * FPS
    ]


def prepare(dry, manifest, edit, output, introduced_path=None):
    cues = read(dry / "timeline.json")
    if [str(c["id"]) for c in cues] != [str(c["id"]) for c in manifest["lines"]]:
        raise ValueError("Timeline and episode manifest cue IDs differ")
    with wave.open(str(dry / "Dialogue.wav"), "rb") as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (
            1,
            2,
            24_000,
        ):
            raise ValueError("Expected 24 kHz mono PCM16 dialogue")
        total, extra = divmod(audio.getnframes(), SAMPLES_PER_FRAME)
        if extra:
            raise ValueError("Dry dialogue is not aligned to 25 fps")
        original = audio.readframes(audio.getnframes())
    if any(
        not 0 <= c["a"] < c["b"] <= total
        or not 0 <= c["samples"] <= (c["b"] - c["a"]) * SAMPLES_PER_FRAME
        for c in cues
    ):
        raise ValueError("Invalid cue bounds or voice sample count")
    shots = manifest["shots"]
    shot_starts = [warp(round(s["at"] * FPS), cues) for s in shots]
    labels = [
        (source_to_edit(at, cues, []), source_to_edit(at + length, cues, []), label)
        for at, length, label in edit.get("labels", [])
    ]
    if not labels and manifest.get("auto_labels", True):
        role_labels = manifest.get("role_labels") or {}
        voices_meta = manifest.get("voices") or {}
        introduced = set(manifest.get("introduced_roles") or [])
        if introduced_path is not None and introduced_path.is_file():
            introduced.update(read(introduced_path))
        seen_roles = set(introduced)
        newly_introduced = []
        for cue in cues:
            role = cue.get("role")
            if not role or role in seen_roles or not cue.get("samples"):
                continue
            seen_roles.add(role)
            title = role_labels.get(role) or (voices_meta.get(role) or {}).get("label")
            if not title:
                continue
            title = str(title).strip()
            if re.search(r"[A-Za-z]{2,}", title):
                raise ValueError(f"Character label must be 100% Japanese (no English/Vietnamese): {title!r}")
            end_f = min(cue["b"], cue["a"] + round(2.8 * FPS))
            if end_f > cue["a"]:
                labels.append((cue["a"], end_f, title))
                newly_introduced.append(role)
        if introduced_path is not None and newly_introduced:
            introduced_path.parent.mkdir(parents=True, exist_ok=True)
            write(introduced_path, sorted(introduced | set(newly_introduced)))
    cuts = sorted(tuple(round(t * FPS) for t in span) for span in edit.get("cuts", []))
    previous = 0
    for start, end in cuts:
        if not previous <= start < end <= total:
            raise ValueError(f"Out-of-range or overlapping cut {(start, end)}")
        if any(start < cue["b"] and cue["a"] < end for cue in cues):
            raise ValueError(f"Cut intersects a subtitle or voiced cue {(start, end)}")
        if any(start < b and a < end for a, b, _ in labels):
            raise ValueError(f"Cut intersects an on-screen label {(start, end)}")
        if any(original[start * SAMPLES_PER_FRAME * 2 : end * SAMPLES_PER_FRAME * 2]):
            raise ValueError(f"Cut contains nonzero dialogue samples {(start, end)}")
        previous = end
    starts = [ripple(start, cuts) for start in shot_starts]
    final = ripple(total, cuts)
    if (
        not starts
        or starts[0] != 0
        or any(a >= b for a, b in zip(starts, starts[1:] + [final]))
    ):
        raise ValueError(
            "Shots must cover the timeline in order, with no collapsed shot"
        )
    updated = [dict(c, a=ripple(c["a"], cuts), b=ripple(c["b"], cuts)) for c in cues]
    output.mkdir(parents=True, exist_ok=False)
    with wave.open(str(output / "Dialogue.wav"), "wb") as audio:
        audio.setparams((1, 2, 24_000, 0, "NONE", "not compressed"))
        keep = zip(
            [0, *[end for _, end in cuts]], [*[start for start, _ in cuts], total]
        )
        for lo, hi in keep:
            audio.writeframesraw(
                original[lo * SAMPLES_PER_FRAME * 2 : hi * SAMPLES_PER_FRAME * 2]
            )
    write(output / "timeline.json", updated)
    result = {
        "frames": final,
        "seconds": final / FPS,
        "shots": [dict(s, start=at) for s, at in zip(shots, starts)],
        "labels": [[ripple(a, cuts), ripple(b, cuts), label] for a, b, label in labels],
        "cuts_seconds": [[a / FPS, b / FPS] for a, b in cuts],
        "gap_review_seconds": inspect(updated, final),
    }
    write(output / "picture-edit.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", type=Path)
    parser.add_argument("dry", type=Path)
    parser.add_argument(
        "edit", type=Path, help="JSON with reviewed cuts in post-VOICEVOX seconds"
    )
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--introduced-roles",
        type=Path,
        help="Optional JSON list tracking roles already introduced in earlier chapters",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.dry, read(args.episode), read(args.edit), args.output, args.introduced_roles),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
