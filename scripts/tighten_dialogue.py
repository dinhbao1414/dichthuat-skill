"""Tighten dialogue pacing between voice generation and illustrated_timeline.py.

1. Pull every cue end in <dry>/timeline.json back to the end of its voice + 0.15 s
   (at least 0.8 s on screen; a role's first voiced cue keeps 2.9 s so the name
   card stays readable). The cue's source end (ob) moves by the same amount, so
   warp() keeps every later shot on the same edit frame.
2. Write <edit.json> cutting each voiceless gap between cues down to 0.25 s pads,
   except that a shot starting inside a gap keeps ~2 s on screen (shared when
   several shots start there) and the episode keeps a 1 s tail. The result stays
   under illustrated_timeline.py's 3 s gap review.
3. Shorten those cuts where a shot would otherwise flash by in under 1.2 s.

The original timeline is kept as timeline.orig.json and every run starts from it,
so the script can be re-run safely. When voices are regenerated (timeline.json no
longer matches what this script wrote), the backup is refreshed automatically.

Usage:
  python -X utf8 scripts/tighten_dialogue.py <episode.json> <dry> <edit.json> \
      [--introduced-roles <series>/introduced-roles.json]
Run it before illustrated_timeline.py, with the same introduced-roles file, and
before that file is updated for this episode (episodes in order).
"""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import wave

from film_picture import warp
from illustrated_timeline import FPS, SAMPLES_PER_FRAME

PAD = 4                   # 0.15 s after the voice ends
MIN_CUE = 20              # 0.8 s minimum subtitle time
LABEL_HOLD = 72           # name card shows min(b, a + 2.8 s); keep a little margin
GAP_PAD = 6               # 0.25 s kept on each side of a gap
MIN_GAP = 19              # gaps up to 0.76 s are left alone
MIN_CUT = 5               # never cut slivers under 0.2 s
SHOT_HOLD = 50            # a shot starting inside a gap keeps 2.0 s
SHARED_HOLD = 45          # split between several shots in one gap
TAIL = 25                 # 1.0 s after the last cue
TAIL_HOLD = 30            # shot hold in the final gap (the tail adds 1 s)
MIN_SHOT = 30             # 1.2 s minimum per shot when a cut inside it allows


def digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def load_cues(dry: Path) -> list[dict]:
    current = dry / "timeline.json"
    orig = dry / "timeline.orig.json"
    marker = dry / "timeline.tightened.sha256"
    text = current.read_text(encoding="utf-8")
    ours = marker.is_file() and marker.read_text(encoding="utf-8").strip() == digest(text)
    if not orig.is_file() or not ours:
        # First run, or voices were regenerated since the last tightening.
        shutil.copy(current, orig)
    return json.loads(orig.read_text(encoding="utf-8"))


def known_roles(manifest: dict, introduced: Path | None) -> set[str]:
    seen = set(manifest.get("introduced_roles") or [])
    if introduced is not None and introduced.is_file():
        seen.update(json.loads(introduced.read_text(encoding="utf-8-sig")))
    return seen


def tighten(cues: list[dict], total: int, manifest: dict, seen: set[str]) -> None:
    labels_on = manifest.get("auto_labels", True)
    titles = dict(manifest.get("role_labels") or {})
    for role, meta in (manifest.get("voices") or {}).items():
        if isinstance(meta, dict) and meta.get("label"):
            titles.setdefault(role, meta["label"])
    for i, c in enumerate(cues):
        nxt = cues[i + 1]["a"] if i + 1 < len(cues) else total
        voice = math.ceil(c.get("samples", 0) / SAMPLES_PER_FRAME)
        tight = c["a"] + voice + PAD
        role = c.get("role")
        if role and role not in seen and c.get("samples"):
            seen.add(role)
            if labels_on and titles.get(role):
                tight = max(tight, c["a"] + LABEL_HOLD)
        tight = max(tight, c["a"] + MIN_CUE)
        new_b = max(c["a"] + voice + 1, min(c["b"], tight, nxt))
        c["ob"] = max(c["oa"] + 1, c["ob"] - (c["b"] - new_b))
        c["b"] = new_b


def gap_cuts(cues: list[dict], shots: list[int], total: int) -> list[list[float]]:
    cuts = []
    for k, c in enumerate(cues):
        last = k == len(cues) - 1
        b = c["b"]
        na = total if last else cues[k + 1]["a"]
        g0, g1 = b + GAP_PAD, na - (TAIL if last else GAP_PAD)
        if na - b <= MIN_GAP or g1 - g0 < MIN_CUT:
            continue
        inside = [s for s in shots if b <= s < g1]
        if len(inside) <= 1:
            hold = TAIL_HOLD if last else SHOT_HOLD
        else:
            hold = (TAIL_HOLD if last else SHARED_HOLD) // len(inside)
        keeps = sorted((max(g0, s), min(g1, max(g0, s) + hold)) for s in inside)
        pos = g0
        for k0, k1 in keeps:
            if k0 - pos >= MIN_CUT:
                cuts.append([pos / FPS, k0 / FPS])
            pos = max(pos, k1)
        if g1 - pos >= MIN_CUT:
            cuts.append([pos / FPS, g1 / FPS])
    return cuts


def hold_short_shots(cuts: list[list[float]], shots: list[int]) -> list[list[float]]:
    """Give back silence inside shots that the cuts made shorter than MIN_SHOT."""
    spans = [[round(a * FPS), round(b * FPS)] for a, b in cuts]

    def ripple(t):
        return t - sum(max(0, min(t, b) - a) for a, b in spans if a < t)

    for start, end in zip(shots, shots[1:]):
        need = MIN_SHOT - (ripple(end) - ripple(start))
        for span in spans:
            if need <= 0:
                break
            take = min(need, min(span[1], end) - max(span[0], start))
            if take <= 0:
                continue
            if span[1] <= end:
                span[1] -= take
            elif span[0] >= start:
                span[0] += take
            else:
                continue
            need -= take
    return [[a / FPS, b / FPS] for a, b in spans if b > a]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("episode", type=Path)
    parser.add_argument("dry", type=Path)
    parser.add_argument("edit", type=Path, help="edit.json to write")
    parser.add_argument("--introduced-roles", type=Path)
    args = parser.parse_args()

    manifest = json.loads(args.episode.read_text(encoding="utf-8-sig"))
    cues = load_cues(args.dry)
    with wave.open(str(args.dry / "Dialogue.wav")) as w:
        total = w.getnframes() // SAMPLES_PER_FRAME

    tighten(cues, total, manifest, known_roles(manifest, args.introduced_roles))
    text = json.dumps(cues, ensure_ascii=False, indent=2)
    (args.dry / "timeline.json").write_text(text, encoding="utf-8")
    (args.dry / "timeline.tightened.sha256").write_text(digest(text), encoding="utf-8")

    shots = sorted(warp(round(s["at"] * FPS), cues) for s in manifest["shots"])
    cuts = hold_short_shots(gap_cuts(cues, shots, total), shots)
    args.edit.write_text(json.dumps({"cuts": cuts, "labels": []}, indent=2), encoding="utf-8")
    print(json.dumps({"cuts": len(cuts), "cut_seconds": round(sum(b - a for a, b in cuts), 2),
                      "dry_seconds": total / FPS,
                      "edited_seconds_estimate": round(total / FPS - sum(b - a for a, b in cuts), 2)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
