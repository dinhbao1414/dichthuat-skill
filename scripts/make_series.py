"""Build illustrated Japanese episodes from <work>/series.json and <work>/tapNN.txt.

The agent writes only those files (format: references/dung-phim-nhanh.md). This script
does the rest and prints a few lines; full logs are in <work>/logs.

  python -X utf8 scripts/make_series.py build --work W --episodes 1-3
      Write episode.json, prompts, plans and the bible, then check the Japanization.
  python -X utf8 scripts/make_series.py run --work W --episodes 1-3 --out-dir OUT [--proxies 40001,40002]
      build, character sheets, voices + images together, image check, pacing, music,
      MP4 render, checks and the joined Final. Safe to run again: only parts whose
      text, prompt or timing changed are redone. Replaced files go to TapNN/old.
      --until images   stop before pacing and render
      --redo 2:05,06   draw these scenes again
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Lock
import time
import urllib.request

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from ingest_source import number_list

MOODS = ("anticipation longing memory fragile resolution comedy magic mystery threat plan "
         "suspicion discovery outro sting").split()
STYLE = ("Single cinematic landscape 16:9 illustration, clean modern urban anime illustration matching the "
         "character reference sheets (same faces and hair), {era}, soft cinematic lighting. "
         "Edge-to-edge composition, keep subjects well inside the frame and keep the lower quarter visually simple. "
         "Pure illustration with zero text, zero subtitles, zero logos, zero watermarks, "
         "no readable writing on signs, screens or paper.")
SHEET = ("Character reference sheet, clean modern urban anime illustration, original fictional character: {who}. "
         "Left: large front bust portrait; right: full-body standing front view. Same single person in both, "
         "plain light grey background, {era}, soft even lighting, no text, no labels, no logos, no watermarks.")
NOBODY = "Absolutely no people, no hands and no faces in frame."
IMAGE_ROUNDS = 3


class Problem(Exception):
    pass


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2),
                    encoding="utf-8")


def digest(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def srt_time(seconds):
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def set_aside(path):
    """Move a file or folder into the episode's old/ folder instead of deleting it."""
    if path.exists():
        old = path.parent / "old" if path.parent.name.startswith("Tap") else path.parent.parent / "old"
        old.mkdir(exist_ok=True)
        k = 1
        while (target := old / f"{path.stem}-{k}{path.suffix}").exists():
            k += 1
        shutil.move(str(path), str(target))


# ---------------------------------------------------------------- series.json

class Series:
    def __init__(self, work):
        self.work = work
        raw = self.raw = read(work / "series.json")
        self.name, self.engine = raw["name"], raw.get("engine", "voicevox").lower()
        self.era = raw.get("era", "present-day Japan")
        self.places, self.chars = raw["places"], raw["chars"]
        if self.engine not in ("voicevox", "elevenlabs"):
            raise Problem("series.json: engine must be voicevox or elevenlabs")
        for key, c in self.chars.items():
            if not re.fullmatch(r"[a-z][a-z0-9]*", key):
                raise Problem(f"series.json: character key {key!r} must be lowercase letters/digits")
            if c.get("look") and not c.get("outfits"):
                raise Problem(f"series.json: {key} needs at least one outfit")

    def voice(self, key):
        v = self.chars[key].get("voice")
        if v is None:
            raise Problem(f"series.json: {key} speaks but has no voice")
        if self.engine == "elevenlabs":
            return v if isinstance(v, dict) else {"voice_id": v}
        if isinstance(v, str):
            name, style, *rest = v.split(":")
            return {"name": name, "style": int(style), "speed": float(rest[0]) if rest else 1.1, "pitch": 0}
        return v

    def reference(self, token):
        """'mio', 'mio.doctor' or 'mio!' (face only) -> key, image name, role text, prompt text."""
        face = token.endswith("!")
        key, _, outfit = token.rstrip("!").partition(".")
        c = self.chars.get(key)
        if not c or not c.get("look"):
            raise Problem(f"unknown character {token!r}")
        outfit = outfit or next(iter(c["outfits"]))
        if outfit not in c["outfits"]:
            raise Problem(f"{key} has no outfit {outfit!r}")
        if face:
            return key, f"{key}-{outfit}.png", f"{c['name']}, face and hair only", c["name"]
        return key, f"{key}-{outfit}.png", f"{c['name']}, {outfit}", f"{c['name']} ({c['look']}, {c['outfits'][outfit]})"


# ---------------------------------------------------------------- tapNN.txt

def parse_time(token, cues):
    """'12.5' seconds, '#7' start of cue 7, '#7+1.5' later than that."""
    if m := re.fullmatch(r"#(\d+)([+-][\d.]+)?", token):
        if int(m[1]) not in cues:
            raise Problem(f"no cue {token}")
        return round(max(0.0, cues[int(m[1])]["a"] + float(m[2] or 0)), 2)
    try:
        return float(token)
    except ValueError:
        raise Problem(f"bad time {token!r}") from None


def parse_span(token, cues):
    """'#7', '#7-9' or '62.5-63.8' -> start, end, source text."""
    if m := re.fullmatch(r"#(\d+)(?:-(\d+))?", token):
        ids = range(int(m[1]), int(m[2] or m[1]) + 1)
        if not ids or any(i not in cues for i in ids):
            raise Problem(f"no cue {token}")
        return cues[ids[0]]["a"], cues[ids[-1]]["b"], "".join(cues[i]["zh"] for i in ids)
    if m := re.fullmatch(r"([\d.]+)-([\d.]+)", token):
        a, b = float(m[1]), float(m[2])
        near = "".join(c["zh"] for c in cues.values() if min(b, c["b"]) - max(a, c["a"]) > 0.1)
        return a, b, near or "……"
    raise Problem(f"bad cue or time span {token!r}")


def parse_episode(series, n):
    source = read(series.work / f"Tap{n:02d}" / "cues.json")
    cues = {c["id"]: c for c in source["cues"]}
    path = series.work / f"tap{n:02d}.txt"
    errors, section = [], None
    lines, shots, music = [], [], []
    for num, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        text = raw.strip()
        if not text or text.startswith("//"):
            continue
        if m := re.fullmatch(r"\[(\w+)\]", text):
            section = m[1]
            continue
        try:
            if section == "lines":
                head, *f = [x.strip() for x in text.split("|")]
                span, _, who = head.partition(" ")
                if len(f) not in (2, 3):
                    raise Problem("expected: #cue who|ja|vi or #cue who|ja|vi|reading")
                who = who.strip()
                if who != "-" and who not in series.chars:
                    raise Problem(f"unknown speaker {who!r}")
                a, b, zh = parse_span(span, cues)
                a = max(a, lines[-1]["b"]) if lines else a
                if b - a < 0.2:
                    raise Problem("overlaps the previous line")
                lines.append({"a": a, "b": b, "zh": zh, "role": None if who == "-" else who,
                              "ja": f[0], "vi": f[1], "reading": f[2] if len(f) > 2 else ""})
            elif section == "shots":
                head, sep, desc = text.partition("|")
                parts = head.split()
                if not sep or len(parts) != 3:
                    raise Problem("expected: time place characters | description")
                at, place, who = parse_time(parts[0], cues), parts[1], parts[2]
                if place not in series.places:
                    raise Problem(f"unknown place {place!r}")
                if shots and at <= shots[-1]["at"]:
                    raise Problem(f"shot at {at:g}s is not after the previous one")
                refs = [] if who in "-*" else [series.reference(t) for t in who.split(",")]
                if len(refs) > 4:
                    raise Problem("at most 4 characters per shot")
                names = {r[0]: r[3] for r in refs}
                if unknown := set(re.findall(r"\{(\w+)\}", desc)) - set(names):
                    raise Problem(f"{', '.join(sorted(unknown))} used in the text but not listed for the shot")
                unnamed = [names[k] for k in names if "{" + k + "}" not in desc]
                desc = re.sub(r"\{(\w+)\}", lambda m: names[m[1]], desc.strip())
                desc += f" Featuring {'; '.join(unnamed)}." if unnamed else ""
                shots.append({"at": at, "refs": [r[1:3] for r in refs], "prompt": " ".join(filter(None, (
                    STYLE.format(era=series.era), desc, NOBODY if who == "-" else "",
                    f"Setting: {series.places[place].rstrip('.')}.")))})
            elif section == "music":
                token, mood = text.split()
                if mood not in MOODS:
                    raise Problem(f"unknown mood {mood!r}; use one of: {' '.join(MOODS)}")
                music.append((parse_time(token, cues), mood))
            else:
                raise Problem("text before [lines], [shots] or [music]")
        except (Problem, ValueError) as exc:
            errors.append(f"tap{n:02d}.txt:{num}: {exc}")
    if not lines or not shots:
        errors.append(f"tap{n:02d}.txt: needs [lines] and [shots]")
    elif shots[0]["at"] != 0:
        errors.append(f"tap{n:02d}.txt: the first shot must start at 0")
    if errors:
        raise Problem("\n".join(errors))
    return {"n": n, "seconds": source["seconds"], "lines": lines, "shots": shots, "music": music or [(0.0, "longing")]}


def plan(name, scenes):
    return {"episode": name, "aspect_ratio": "16:9", "muse_model": "muse-image", "concurrency": 16,
            "prompts": "dg-veo3-prompts.md", "scenes": scenes}


def write_plan(folder, name, rows):
    """rows: (id, prompt, [(image name, role)])."""
    write(folder / "dg-veo3-prompts.md", f"# {name}\n\n" + "\n".join(f"## Cảnh {i}\n\n{p}\n" for i, p, _ in rows))
    write(folder / "dg-veo3-plan.json", plan(name, [
        {"id": i, "references": [{"path": f"character-refs/{f}", "role": r} for f, r in refs]} for i, _, refs in rows]))


def build(series, numbers):
    episodes, errors = [], []
    for n in numbers:
        try:
            episodes.append(parse_episode(series, n))
        except (Problem, FileNotFoundError) as exc:
            errors.append(str(exc))
    if errors:
        raise Problem("\n".join(errors))
    labels = {k: c["label"] for k, c in series.chars.items() if c.get("label")}
    write(series.work / "series-bible.json", {
        "series": series.name, "voice_engine": series.engine, "role_labels": labels,
        "voices": {k: c["voice"] for k, c in series.chars.items() if c.get("voice")},
        "mapping": series.raw.get("mapping", {}), "keep_foreign": series.raw.get("keep_foreign", [])})
    for ep in episodes:
        d = series.work / f"Tap{ep['n']:02d}"
        rows = [{"id": str(i), "role": x["role"], "zh": x["zh"], "ja": x["ja"], "vi": x["vi"],
                 **({"reading": x["reading"]} if x["reading"] else {})} for i, x in enumerate(ep["lines"], 1)]
        roles = sorted({r["role"] for r in rows if r["role"]})
        ep["voices"] = {r: series.voice(r) for r in roles}
        write(d / "source.zh.srt", "\n".join(
            f"{i}\n{srt_time(x['a'])} --> {srt_time(x['b'])}\n{x['zh']}\n" for i, x in enumerate(ep["lines"], 1)))
        write(d / "episode.json", {
            "version": 1, "source_srt": "source.zh.srt", "source_seconds": max(ep["seconds"], ep["lines"][-1]["b"]),
            "role_labels": {r: labels[r] for r in roles if r in labels}, "voices": ep["voices"], "lines": rows,
            "shots": [{"at": s["at"], "image": f"illustrations-dg/scene-{i:02d}.png"}
                      for i, s in enumerate(ep["shots"], 1)],
            "labels": [], "music": []})
        write_plan(d, f"{series.name}-{ep['n']}",
                   [(f"{i:02d}", s["prompt"], s["refs"]) for i, s in enumerate(ep["shots"], 1)])
        p = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "check_japanization.py"), str(d / "episode.json"),
                            "--bible", str(series.work / "series-bible.json"), "--series-name", series.name],
                           capture_output=True, text=True, encoding="utf-8")
        try:
            report = json.loads(p.stdout)
        except ValueError:
            raise Problem(f"check_japanization failed: {p.stderr[-400:]}") from None
        for kind in ("errors", "warnings"):
            errors += [f"Tap{ep['n']:02d} {e['where']} {e['id']}: {e['reason']}" for e in report[kind]]
        if len(ep["shots"]) < 10:
            errors.append(f"Tap{ep['n']:02d}: only {len(ep['shots'])} shots, write at least 10")
        print(f"Tap{ep['n']:02d} built: {len(rows)} lines, {len(ep['shots'])} shots")
    if errors:
        raise Problem("\n".join(errors))
    return episodes


# ---------------------------------------------------------------- running steps

class Runner:
    def __init__(self, series, episodes, args):
        self.series, self.episodes, self.args = series, episodes, args
        self.work, self.started, self.lock = series.work, False, Lock()
        self.env = {**os.environ, "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        self.state_path = self.work / "state.json"
        self.state = read(self.state_path) if self.state_path.is_file() else {}

    def folder(self, n):
        return self.work / f"Tap{n:02d}"

    def done(self, key, value=None):
        """Read a recorded fingerprint, or record one."""
        if value is None:
            return self.state.get(key)
        with self.lock:
            self.state[key] = value
            write(self.state_path, dict(sorted(self.state.items())))

    def script(self, log, name, *args, check=True):
        path = self.work / "logs" / f"{log}.log"
        path.parent.mkdir(exist_ok=True)
        with path.open("w", encoding="utf-8") as out:
            code = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / f"{name}.py"), *map(str, args)],
                                  stdout=out, stderr=subprocess.STDOUT, env=self.env).returncode
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if code and check:
            tail = "\n".join(line[:300] for line in text.splitlines()[-6:])
            raise Problem(f"{name} failed ({log}). Log: {path}\n{tail}")
        return text

    def each(self, task, width):
        """Run task(episode) for all episodes; report every failure together."""
        def safe(ep):
            try:
                return task(ep)
            except Problem as exc:
                return exc
        with ThreadPoolExecutor(width) as pool:
            results = list(pool.map(safe, self.episodes))
        if bad := [str(r) for r in results if isinstance(r, Problem)]:
            raise Problem("\n".join(bad))
        return results

    # voices
    def voices(self):
        series = self.series
        if series.engine == "elevenlabs":
            write(self.work / "voice-map.json", {k: series.voice(k) for k, c in series.chars.items() if c.get("voice")})

        def one(ep):
            n, d = ep["n"], self.folder(ep["n"])
            mark = digest(series.engine, ep["voices"], [
                [x["a"], x["b"], x["role"], x["ja"], x["reading"]] for x in ep["lines"]], ep["seconds"])
            if (d / "dry" / "Dialogue.wav").is_file() and self.done(f"voice{n}") == mark:
                return "kept"
            set_aside(d / "dry")
            if series.engine == "elevenlabs":
                self.script(f"voice{n}", "elevenlabs_voices", d / "episode.json", d / "dry",
                            "--voice-map", self.work / "voice-map.json")
            else:
                self.script(f"voice{n}", "prepare_capcut_audio", d / "episode.json", d / "dry")
            self.done(f"voice{n}", mark)
            return "made"
        print("voices:", ", ".join(self.each(one, 3)), flush=True)

    # images
    def services(self):
        """Start muse2api and its proxies; remember whether they were already running."""
        try:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:18610/readyz", timeout=4)
        except OSError:
            self.started = True
        extra = ["--proxies", self.args.proxies] if self.args.proxies else []
        if extra:
            self.env["MUSE2API_SURF_PROXY_URL"] = "http://127.0.0.1:18686"
        self.script("services", "start_services", *extra)

    def scene_marks(self, folder):
        prompts = dict(re.findall(r"(?ms)^## Cảnh (\d+)\n\n(.*?)\n(?=\n## Cảnh |\Z)",
                                  (folder / "dg-veo3-prompts.md").read_text(encoding="utf-8")))
        marks = {}
        for s in read(folder / "dg-veo3-plan.json")["scenes"]:
            refs = [[r["role"], sha256((folder / r["path"]).read_bytes()).hexdigest()] for r in s["references"]]
            marks[s["id"]] = digest(prompts[s["id"]], refs)
        return marks

    def bad_images(self, folders):
        """Copies of a reference, duplicates of another scene, unreadable or wrong shape."""
        from PIL import Image
        refs = {sha256(p.read_bytes()).hexdigest() for p in (self.work / "refs").glob("*.png")}
        seen, bad = {}, {}
        for f in folders:
            for p in sorted((f / "illustrations-dg").glob("scene-*.png")):
                h = sha256(p.read_bytes()).hexdigest()
                try:
                    with Image.open(p) as im:
                        w, hgt = im.size
                        im.verify()
                    shape_ok = w >= 1200 and abs(w / hgt - 16 / 9) <= 0.03
                except Exception:
                    shape_ok = False
                why = "copy of a reference" if h in refs else f"same as {seen[h]}" if h in seen else "" if shape_ok else "wrong size"
                if why:
                    bad[(f, p.stem[-2:] if len(p.stem) == 8 else p.stem.split("-")[1])] = why
                seen.setdefault(h, f"{f.name} {p.stem}")
        return bad

    def draw(self, folders, redo=()):
        """Generate every missing, changed or rejected scene; returns how many were drawn."""
        drawn = 0
        for f, sid in redo:
            set_aside(f / "illustrations-dg" / f"scene-{sid}.png")
        for attempt in range(IMAGE_ROUNDS):
            jobs = []
            for f in folders:
                marks, ids = self.scene_marks(f), []
                for sid, mark in marks.items():
                    image, key = f / "illustrations-dg" / f"scene-{sid}.png", f"{f.name}/{sid}"
                    if image.is_file() and self.done(key) in (None, mark, f"sent {mark}"):
                        if self.done(key) is None:
                            self.done(key, mark)     # image made before this script kept records
                        continue
                    set_aside(image)
                    ids.append(sid)
                for image in (f / "illustrations-dg").glob("scene-*.png"):
                    if image.stem.split("-")[1] not in marks:
                        set_aside(image)             # scene no longer in the script
                if ids:
                    jobs.append((f, ids, marks))
            if not jobs:
                return drawn
            if attempt == 0:
                self.services()

            for f, ids, marks in jobs:
                for sid in ids:
                    self.done(f"{f.name}/{sid}", f"sent {marks[sid]}")
            # Whole episodes share one queue; single scenes need a call per episode.
            whole = [j for j in jobs if len(j[1]) == len(j[2])]
            calls = [(f"images-{len(whole)}-episodes", [j[0] for j in whole], [])] if whole else []
            calls += [(f"images-{f.name}", [f], [x for sid in ids for x in ("--scene", sid)])
                      for f, ids, marks in jobs if len(ids) < len(marks)]
            group = f"r{int(time.time())}"
            with ThreadPoolExecutor(len(calls)) as pool:
                list(pool.map(lambda c: self.script(
                    c[0], "muse2api_images", *(f / "dg-veo3-plan.json" for f in c[1]), "--group", group,
                    "--concurrency", max(1, 16 // len(calls)), *c[2], check=False), calls))
            drawn += sum(len(j[1]) for j in jobs)
            for (f, sid), why in self.bad_images(folders).items():
                print(f"  redraw {f.name} {sid}: {why}", flush=True)
                set_aside(f / "illustrations-dg" / f"scene-{sid}.png")
        missing = [f"{f.name} {sid}" for f in folders for sid in self.scene_marks(f)
                   if not (f / "illustrations-dg" / f"scene-{sid}.png").is_file()]
        if missing:
            raise Problem(f"images still missing after {IMAGE_ROUNDS} rounds: {', '.join(missing)}. "
                          f"See {self.work / 'logs'}; run the same command again to continue.")
        return drawn

    def characters(self):
        """Draw a sheet for each outfit in use: first outfits first, then the ones that copy that face."""
        s, used = self.series, {f for ep in self.episodes for shot in ep["shots"] for f, _ in shot["refs"]}
        for stage in "ab":
            rows, names = [], []
            for key, c in s.chars.items():
                for i, (outfit, wear) in enumerate((c.get("outfits") or {}).items()):
                    name = f"{key}-{outfit}.png"
                    base = f"{key}-{next(iter(c['outfits']))}.png"
                    needed = name in used or (i == 0 and any(u.startswith(f"{key}-") for u in used))
                    if (stage == "a") != (i == 0) or not needed or (self.work / "refs" / name).is_file():
                        continue
                    who = f"{c['look']}, wearing {wear}" if i == 0 else \
                        f"the same person as the reference image ({c['look']}), now wearing {wear}"
                    rows.append((f"{len(rows) + 1:02d}", SHEET.format(who=who, era=s.era),
                                 [] if i == 0 else [(base, c["name"])]))
                    names.append(name)
            if not rows:
                continue
            f = self.work / f"Tap-refs-{digest(names)[:6]}"
            write_plan(f, f"{s.name}-refs", rows)
            self.copy_refs(f)
            self.draw([f])
            (self.work / "refs").mkdir(exist_ok=True)
            for (sid, _, _), name in zip(rows, names):
                shutil.copy(f / "illustrations-dg" / f"scene-{sid}.png", self.work / "refs" / name)
            print(f"characters: {', '.join(n[:-4] for n in names)}", flush=True)

    def copy_refs(self, folder):
        for s in read(folder / "dg-veo3-plan.json")["scenes"]:
            for r in s["references"]:
                target = folder / r["path"]
                source = self.work / "refs" / target.name
                if not target.is_file() or target.read_bytes() != source.read_bytes():
                    target.parent.mkdir(exist_ok=True)
                    shutil.copy(source, target)

    def images(self):
        folders = [self.folder(ep["n"]) for ep in self.episodes]
        redo = []
        for part in self.args.redo or []:
            n, _, ids = part.partition(":")
            redo += [(self.folder(int(n)), f"{int(i):02d}") for i in ids.split(",")]
        try:
            self.characters()
            for f in folders:
                self.copy_refs(f)
            drawn = self.draw(folders, redo)
        finally:
            if self.started:
                self.script("services-stop", "start_services", "--stop", check=False)
        total = sum(len(ep["shots"]) for ep in self.episodes)
        print(f"images: {total} ready, {drawn} drawn", flush=True)

    # pacing, music, render
    def earlier_roles(self, n):
        """Roles that already spoke in earlier episodes, so their name card is not repeated."""
        roles = set(self.series.raw.get("introduced", []))
        for f in self.work.glob("Tap*/episode.json"):
            if f.parent.name[3:].isdigit() and int(f.parent.name[3:]) < n:
                roles |= {x["role"] for x in read(f)["lines"] if x["role"]}
        return sorted(roles)

    def finish(self, ep):
        n, d = ep["n"], self.folder(ep["n"])
        name, out = self.series.name, self.args.out_dir
        mp4 = out / f"{n} {name}.mp4"
        intro = self.earlier_roles(n)
        cut = digest(self.done(f"voice{n}"), [s["at"] for s in ep["shots"]], intro, read(d / "episode.json")["role_labels"],
                     sha256((SCRIPTS / "tighten_dialogue.py").read_bytes()).hexdigest())
        if not (d / "edited" / "Dialogue.wav").is_file() or self.done(f"cut{n}") != cut:
            set_aside(d / "edited")
            write(d / "introduced.json", intro)
            common = (d / "episode.json", d / "dry", d / "edit.json")
            self.script(f"tighten{n}", "tighten_dialogue", *common, "--introduced-roles", d / "introduced.json")
            self.script(f"timeline{n}", "illustrated_timeline", *common, d / "edited",
                        "--introduced-roles", d / "introduced.json")
            self.done(f"cut{n}", cut)
        edit = read(d / "edited" / "picture-edit.json")
        gaps = [f"{a:.0f}-{b:.0f}s" for a, b in edit["gap_review_seconds"]]
        if long := [g for g, (a, b) in zip(gaps, edit["gap_review_seconds"]) if b - a > 8]:
            raise Problem(f"Tap{n:02d}: long silence left at {', '.join(long)}")

        package = d / "audio" / "package" / "pc-audio-package.json"
        score = digest(cut, ep["music"], self.args.music)
        if not package.is_file() or self.done(f"score{n}") != score:
            set_aside(d / "audio")
            args = []
            if self.args.music != "off":
                write(d / "spotting.json", self.spotting(ep, d, edit["seconds"]))
                args = ["--spotting", d / "spotting.json"]
            self.script(f"score{n}", "prepare_illustrated_score", d / "edited", d / "audio",
                        "--music", self.args.music, *args)
            self.done(f"score{n}", score)

        images = [sha256((d / s["image"]).read_bytes()).hexdigest() for s in read(d / "episode.json")["shots"]]
        film = digest(score, images, [x["ja"] for x in ep["lines"]], str(mp4),
                      sha256((SCRIPTS / "render_illustrated_ffmpeg.py").read_bytes()).hexdigest())
        if not mp4.is_file() or self.done(f"film{n}") != film:
            self.script(f"render{n}", "render_illustrated_ffmpeg", d / "episode.json", d / "edited", package,
                        "--out-dir", out, "--episode-num", n, "--series-name", name)
            self.done(f"film{n}", film)
        self.script(f"srt{n}", "validate_srt", out / f"{n} {name}.ja.srt")
        starts = [s["start"] / 25 for s in edit["shots"]] + [edit["seconds"]]
        longest = max(b - a for a, b in zip(starts, starts[1:]))
        note = f", longest shot {longest:.1f}s (split it)" if longest > 9 else ""
        note += f", pictures without speech at {', '.join(gaps)}" if gaps else ""
        return f"Tap{n:02d}: {self.probe(mp4)}, {len(ep['shots'])} images{note}"

    @staticmethod
    def spotting(ep, d, total):
        timeline, lines = read(d / "edited" / "timeline.json"), ep["lines"]
        starts = []
        for at, mood in ep["music"]:
            k = next((i for i, x in enumerate(lines) if x["b"] > at), len(lines) - 1)
            starts.append((max(0.0, timeline[k]["a"] / 25 - 0.3) if starts else 0.0, mood))
        cues = []
        for i, (a, mood) in enumerate(starts):
            b = starts[i + 1][0] if i + 1 < len(starts) else total
            if b - a < 1:
                raise Problem(f"Tap{ep['n']:02d}: music change {i + 1} is too close to the next one")
            cues.append({"id": f"M{i + 1:02d}", "from": round(a, 2), "to": round(b, 2), "mood": mood,
                         "motif_index": 2, "target_rms_dbfs": -31, "purpose": f"{mood} beat"})
        return {"cues": cues, "silence": []}

    @staticmethod
    def probe(path):
        config = SCRIPTS.parent / "windows-runtime.json"
        exe = (read(config).get("ffprobe") if config.is_file() else None) or "ffprobe"
        p = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,avg_frame_rate",
                            "-of", "json", str(path)], capture_output=True, text=True)
        data = json.loads(p.stdout or "{}")
        kinds = {s["codec_type"]: s for s in data.get("streams", [])}
        v = kinds.get("video", {})
        if (v.get("width"), v.get("height"), v.get("avg_frame_rate")) != (1920, 1080, "50/1") or "audio" not in kinds:
            raise Problem(f"unexpected video format in {path}: {v}")
        return f"{float(data['format']['duration']):.1f}s 1920x1080 50fps"

    def overview(self):
        """All scenes on small numbered sheets (100 per sheet), so one look finds a wrong picture."""
        from PIL import Image, ImageDraw
        w, h, cols = 198, 111, 10
        images = [(ep["n"], p) for ep in self.episodes
                  for p in sorted((self.work / f"Tap{ep['n']:02d}" / "illustrations-dg").glob("scene-*.png"))]
        sheets = []
        for start in range(0, len(images), 100):
            part = images[start:start + 100]
            sheet = Image.new("RGB", (w * cols, h * -(-len(part) // cols)))
            for i, (n, path) in enumerate(part):
                with Image.open(path) as im:
                    small = im.convert("RGB").resize((w, h))
                ImageDraw.Draw(small).text((3, 2), f"{n}:{path.stem[6:]}", fill="yellow", stroke_width=1, stroke_fill="black")
                sheet.paste(small, (i % cols * w, i // cols * h))
            sheets.append(self.work / f"overview-{start // 100 + 1}.jpg")
            sheet.save(sheets[-1], quality=85)
        return sheets

    def run(self):
        t0 = time.monotonic()
        with ThreadPoolExecutor(2) as pool:            # voices and images do not depend on each other
            jobs = [pool.submit(self.voices), pool.submit(self.images)]
            errors = [str(e) for j in jobs if (e := j.exception())]
        if errors:
            raise Problem("\n".join(errors))
        print("look once: " + ", ".join(map(str, self.overview())), flush=True)
        if self.args.until == "images":
            return
        self.args.out_dir.mkdir(parents=True, exist_ok=True)
        print("\n".join(self.each(self.finish, 3)), flush=True)
        numbers = [ep["n"] for ep in self.episodes]
        text = self.script("final", "concat_final", "--out-dir", self.args.out_dir, "--series-name", self.series.name,
                           "--episodes", ",".join(map(str, numbers)))
        if not re.search(r'"duration_ok": true', text):
            raise Problem(f"Final length does not match. Log: {self.work / 'logs' / 'final.log'}")
        final = self.args.out_dir / f"{self.series.name} - Final.mp4"
        self.script("srt-final", "validate_srt", final.with_suffix(".ja.srt"))
        print(f"Final: {self.probe(final)}\nDONE in {round((time.monotonic() - t0) / 60, 1)} min: {self.args.out_dir}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("build", "run"))
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--episodes", required=True, help="e.g. 1-3 or 1,4")
    ap.add_argument("--out-dir", type=Path, help="Folder for the MP4 files (ask the user)")
    ap.add_argument("--proxies", help="Local HTTP proxy ports to use instead of SurfProxyManager")
    ap.add_argument("--music", choices=("required", "auto", "off"), default="required")
    ap.add_argument("--until", choices=("images", "end"), default="end")
    ap.add_argument("--redo", action="append", metavar="EP:SCENES", help="Draw scenes again, e.g. 2:05,06")
    args = ap.parse_args()
    args.work = args.work.resolve()
    if args.command == "run" and args.until == "end" and not args.out_dir:
        ap.error("--out-dir is required")
    try:
        series = Series(args.work)
        episodes = build(series, number_list(args.episodes))
        if args.command == "run":
            Runner(series, episodes, args).run()
    except (Problem, KeyError, FileNotFoundError) as exc:
        print(f"STOPPED\n{exc if isinstance(exc, Problem) else type(exc).__name__ + ': ' + str(exc)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
