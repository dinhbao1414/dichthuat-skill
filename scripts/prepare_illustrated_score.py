"""Package edited dialogue and, when available, generate a local MusicVAE score."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from illustrated_timeline import read, write

SCRIPTS = Path(__file__).resolve().parent


def check_runtime(config):
    music = config.get("musicvae", {})
    missing = []
    for key in ("node", "python_numpy"):
        if not music.get(key) or not shutil.which(music[key]):
            missing.append(f"musicvae.{key}")
    for key in ("runtime", "checkpoint", "piano", "samples"):
        if not music.get(key) or not Path(music[key]).is_dir():
            missing.append(f"musicvae.{key}")
    if not config.get("ffmpeg") or not shutil.which(config["ffmpeg"]):
        missing.append("ffmpeg")
    if missing:
        return missing
    node, runtime, checkpoint = (
        Path(music[k]) for k in ("node", "runtime", "checkpoint")
    )
    probes = [
        (
            "Node >=18, @magenta/music 1.23.1 and TensorFlow.js",
            [
                str(node),
                "-e",
                "if (+process.versions.node.split('.')[0] < 18) process.exit(1); "
                "const r = require('module').createRequire(process.argv[1]); "
                "if (r('@magenta/music/package.json').version !== '1.23.1') process.exit(1); "
                "r.resolve('@magenta/music/node/music_vae'); r.resolve('@tensorflow/tfjs');",
                str(runtime.resolve() / "package.json"),
            ],
        ),
        ("Python NumPy", [music["python_numpy"], "-c", "import numpy"]),
    ]
    for label, command in probes:
        if subprocess.run(command, capture_output=True, timeout=30).returncode:
            missing.append(label)
    for name in ("config.json", "weights_manifest.json"):
        if not (checkpoint / name).is_file():
            missing.append(f"checkpoint/{name}")
    if (checkpoint / "weights_manifest.json").is_file():
        for group in read(checkpoint / "weights_manifest.json"):
            missing.extend(
                f"checkpoint/{name}"
                for name in group["paths"]
                if not (checkpoint / name).is_file()
            )
    for key, names in (
        ("piano", [f"Player_dyn1_rr1_{i:03}.wav" for i in range(12, 27, 2)]),
        ("samples", ["cello-A2.wav", "violin-A3.wav", "pizz-C3.wav", "glock-C5.wav"]),
    ):
        missing.extend(
            f"{key}/{name}" for name in names if not (Path(music[key]) / name).is_file()
        )
    return missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "edited", type=Path, nargs="?", help="Output of illustrated_timeline.py"
    )
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument(
        "--runtime", type=Path, default=SCRIPTS.parent / "windows-runtime.json"
    )
    parser.add_argument("--music", choices=("auto", "required", "off"), default="auto")
    parser.add_argument(
        "--spotting", type=Path, help="JSON cues and silence in edited seconds"
    )
    parser.add_argument(
        "--motifs",
        type=Path,
        help="Reuse an existing MusicVAE motif bank for continuity",
    )
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if not args.check_only and (args.edited is None or args.output is None):
        parser.error("edited and output are required")
    config = read(args.runtime) if args.runtime.is_file() else {}
    missing = [] if args.music == "off" else check_runtime(config)
    status = (
        "disabled" if args.music == "off" else "unavailable" if missing else "ready"
    )
    report = {"music": status, "missing": missing}
    if args.check_only or (missing and args.music == "required"):
        print(json.dumps(report, ensure_ascii=False))
        return 2 if missing and args.music == "required" else 0

    timeline = args.edited.resolve() / "timeline.json"
    dialogue = timeline.parent / "Dialogue.wav"
    if not timeline.is_file() or not dialogue.is_file():
        raise FileNotFoundError("Prepare the edited timeline and Dialogue.wav first")
    if status == "ready":
        if args.spotting is None:
            parser.error("Provide a reviewed --spotting plan or choose --music off")
        spotting = read(args.spotting)
        if not spotting.get("cues"):
            parser.error(
                "The spotting plan needs at least one music cue. Use --music off for a dry episode."
            )
    start = time.perf_counter()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    score = timeline.parent
    if status == "ready":
        music = config["musicvae"]
        motifs = args.motifs.resolve() if args.motifs else output / "motifs.json"
        if args.motifs is None:
            subprocess.run(
                [
                    music["node"],
                    str(SCRIPTS / "musicvae_generate.cjs"),
                    music["runtime"],
                    music["checkpoint"],
                    str(motifs),
                ],
                check=True,
            )
        score = output / "score"
        plan = {
            **spotting,
            "timebase": "edited",
            "timeline": str(timeline),
            "dialogue": str(dialogue),
            "motifs": str(motifs),
            "ffmpeg": config["ffmpeg"],
            "piano": music["piano"],
            "samples": music["samples"],
        }
        write(output / "musicvae-plan.json", plan)
        subprocess.run(
            [
                music["python_numpy"],
                str(SCRIPTS / "musicvae_arrange.py"),
                str(output / "musicvae-plan.json"),
                str(score),
            ],
            check=True,
        )
        report["music"] = "generated"
    command = [
        sys.executable,
        str(SCRIPTS / "prepare_pc_audio_package.py"),
        str(timeline),
        str(score),
        str(output / "package"),
    ]
    if status != "ready":
        command.append("--dry")
    subprocess.run(command, check=True)
    report["elapsed_seconds"] = round(time.perf_counter() - start, 3)
    write(output / "music-status.json", report)
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
