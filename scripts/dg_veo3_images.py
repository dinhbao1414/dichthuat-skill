"""Submit or resume one group of DG VEO3 illustrated scenes through the local API."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from PIL import Image, ImageOps

from illustrated_timeline import read, write

TERMINAL = {"completed", "partial", "failed", "canceled"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def call(method, route, payload=None):
    runtime = read(
        Path(os.environ["LOCALAPPDATA"]) / "DGVeo3Auto/api_runtime_ticket.json"
    )
    endpoint = urlsplit(runtime["endpoint"])
    if (endpoint.scheme, endpoint.hostname, endpoint.path) != (
        "http",
        "127.0.0.1",
        "/v1",
    ) or any((endpoint.username, endpoint.password, endpoint.query, endpoint.fragment)):
        raise ValueError("Expected a DG VEO3 loopback /v1 endpoint")
    key = os.environ.get("DG_VEO3_API_KEY")
    if not key:
        key = read(Path(os.environ["APPDATA"]) / "auto-veo3/dg_local_api_config.json")[
            "apiKey"
        ]
    request = Request(
        runtime["endpoint"] + route,
        method=method,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={
            "X-API-Key": key,
            "X-Local-Ticket": runtime["ticket"],
            "Content-Type": "application/json",
        },
    )
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            request, timeout=30
        ) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"DG VEO3 {method} {route}: HTTP {exc.code}") from None
    if not result.get("ok"):
        code = result.get("error", {}).get("code", "")
        raise RuntimeError(
            f"DG VEO3 {method} {route}: {code if re.fullmatch('[A-Z0-9_]{1,60}', code or '') else 'request failed'}"
        )
    return result


def poll(job_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", job_id):
        raise ValueError("Invalid job ID")
    return call("GET", f"/jobs/{job_id}")["job"]


def local_file(base, name):
    path = (base / name).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise FileNotFoundError(
            f"Episode file missing or outside episode folder: {name}"
        )
    return path


def load_scenes(path, selected):
    plan = read(path)
    if plan.get("aspect_ratio", "16:9") != "16:9":
        raise ValueError("This workflow requires 16:9 images")
    base = path.parent
    raw = local_file(base, plan["prompts"]).read_text(encoding="utf-8-sig")
    prompts = dict(re.findall(r"(?ms)^## Cảnh (\d+)\s*\n\s*(.*?)(?=^## Cảnh |\Z)", raw))
    if len({s["id"] for s in plan["scenes"]}) != len(plan["scenes"]):
        raise ValueError("Duplicate scene ID in plan")
    scenes, ref_hashes = [], {}
    for scene in plan["scenes"]:
        code = scene["id"]
        if selected and code not in selected:
            continue
        if not re.fullmatch(r"\d{2,5}", code) or not prompts.get(code, "").strip():
            raise ValueError(f"Missing prompt or invalid scene ID: {code}")
        refs = scene.get("references", [])
        paths = [local_file(base, ref["path"]) for ref in refs]
        for ref in paths:
            with Image.open(ref) as picture:
                picture.verify()
            ref_hashes[str(ref)] = sha256(ref.read_bytes()).hexdigest()
        roles = " ".join(
            f"Reference image {n}: {ref['role']}." for n, ref in enumerate(refs, 1)
        )
        prompt = prompts[code].strip()
        if roles:
            prompt = f"{roles} Retain character identity, wardrobe and illustrated style in this new shot. {prompt}"
        scenes.append(
            {"sceneCode": code, "prompt": prompt, "refImages": [str(p) for p in paths]}
        )
    if not scenes or (selected and len(scenes) != len(selected)):
        raise ValueError("Select known scene IDs once each")
    payload = {
        "workflow": "banana-image",
        "model": plan.get("model", "nano_banana_pro"),
        "aspect_ratio": "16:9",
        "num_outputs": 1,
        "upscale": "none",
        "wait": False,
        "remove_watermark": plan.get("remove_watermark", True),
        "auto_fix_prompt": False,
    }
    concurrency = plan.get("concurrency", 2)
    if not isinstance(concurrency, int) or concurrency < 1:
        raise ValueError("Concurrency must be a positive integer")
    signature = sha256(
        json.dumps([payload, concurrency, scenes, ref_hashes], sort_keys=True).encode()
    ).hexdigest()
    return payload, concurrency, scenes, signature


def save_art(job, ids, job_dir, art):
    saved = []
    for scene in job["scenes"]:
        code = ids[0] if len(ids) == 1 else str(scene.get("sceneCode", "")).zfill(2)
        if code not in ids:
            raise ValueError(f"Unexpected scene code: {code}")
        if scene["status"] not in {"completed", "skipped"}:
            continue
        source = Path(scene.get("primaryOutputPath") or scene["outputs"][0]).resolve()
        if not source.is_relative_to(job_dir.resolve()) or not source.is_file():
            raise ValueError(f"Unexpected output path for {code}")
        target = art / f"scene-{code}.png"
        with Image.open(source) as image:
            upright = ImageOps.exif_transpose(image)
            if abs(upright.width / upright.height / (16 / 9) - 1) > 0.04:
                raise ValueError(
                    f"Scene {code} has the wrong aspect ratio: {upright.size}"
                )
            with tempfile.NamedTemporaryFile(dir=art, delete=False) as stream:
                temp = Path(stream.name)
                try:
                    upright.convert("RGB").save(stream, "PNG")
                except Exception:
                    stream.close()
                    temp.unlink()
                    raise
        temp.replace(target)
        saved.append(code)
    return saved


def store_receipt(path, data):
    temp = path.with_suffix(".tmp")
    write(temp, data)
    temp.replace(path)


def run_group(plan, group, selected, retry, timeout):
    payload, concurrency, scenes, signature = load_scenes(plan, selected)
    art = plan.parent / "illustrations-dg"
    jobs = art / "dg-jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    receipt = jobs / f"{group}.json"
    lock = jobs / f"{group}.lock"
    lock.touch(exist_ok=False)
    try:
        return process_group(
            receipt, art, payload, concurrency, scenes, signature, retry, timeout
        )
    finally:
        lock.unlink(missing_ok=True)


def process_group(
    receipt, art, payload, concurrency, scenes, signature, retry, timeout
):
    ids = [s["sceneCode"] for s in scenes]
    previous = read(receipt) if receipt.is_file() else None
    if previous and previous["signature"] != signature:
        raise ValueError("The group plan changed. Use a new group for revised scenes.")
    saved = set(previous.get("saved", [])) if previous else set()
    saved = {code for code in saved if (art / f"scene-{code}.png").is_file()}
    if saved == set(ids):
        print(
            json.dumps({"group": receipt.stem, "saved": sorted(saved), "reused": True})
        )
        return 0
    if previous and not previous.get("id"):
        raise RuntimeError(
            "A submission has no confirmed job ID. Check the DG queue before using a new group."
        )
    retry_terminal = False
    if previous and retry:
        job = poll(previous["id"])
        retry_terminal = job["status"] in TERMINAL
        if retry_terminal:
            saved.update(
                save_art(job, previous["active"], Path(previous["output"]), art)
            )
            if "elapsed_seconds" not in previous:
                previous["elapsed_seconds"] = round(
                    time.time() - previous["started_at_unix"], 3
                )
    submit = previous is None or (retry_terminal and saved != set(ids))
    if submit:
        remaining = [s for s in scenes if s["sceneCode"] not in saved]
        out = Path(tempfile.mkdtemp(prefix=f"{receipt.stem}-", dir=receipt.parent))
        state = {
            "signature": signature,
            "active": [s["sceneCode"] for s in remaining],
            "output": str(out),
            "saved": sorted(saved),
            "started_at_unix": time.time(),
            "id": None,
        }
        if previous:
            state["prior_attempts"] = [
                *previous.get("prior_attempts", []),
                {k: previous[k] for k in ("id", "started_at_unix", "elapsed_seconds")},
            ]
        store_receipt(receipt, state)
        payload["output_dir"] = str(out)
        if len(remaining) == 1:
            scene = remaining[0]
            response = call(
                "POST",
                "/images/generations",
                {
                    **payload,
                    "prompt": scene["prompt"],
                    "ref_images": scene["refImages"],
                },
            )
        else:
            response = call(
                "POST",
                "/images/batches",
                {
                    **payload,
                    "scenes": remaining,
                    "concurrency": concurrency,
                    "create_episode_subfolder": False,
                    "skip_existing": True,
                },
            )
        state["id"] = response["job"]["id"]
        store_receipt(receipt, state)
    else:
        state = previous
    deadline = time.monotonic() + timeout
    while True:
        job = poll(state["id"])
        if job["status"] in TERMINAL:
            saved.update(save_art(job, state["active"], Path(state["output"]), art))
            state["saved"] = sorted(saved)
            if "elapsed_seconds" not in state:
                state["elapsed_seconds"] = round(
                    time.time() - state["started_at_unix"], 3
                )
            store_receipt(receipt, state)
            print(
                json.dumps(
                    {
                        "job": state["id"],
                        "status": job["status"],
                        "saved": sorted(saved),
                        "missing": sorted(set(ids) - saved),
                        "elapsed_seconds": state["elapsed_seconds"],
                    }
                )
            )
            return 0 if saved == set(ids) else 2
        if time.monotonic() >= deadline:
            raise TimeoutError(
                "Job still running. Use the same group to resume polling."
            )
        time.sleep(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, nargs="?")
    parser.add_argument("--group", default="main")
    parser.add_argument("--scene", action="append", default=[])
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--timeout", type=int, default=900)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--health", action="store_true")
    mode.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if args.health:
        call("GET", "/health")
        print("DG VEO3 Local API is reachable")
        return 0
    if (
        not args.plan
        or not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", args.group)
        or args.timeout < 1
    ):
        parser.error("A plan, a valid group name and positive timeout are required")
    plan = args.plan.resolve()
    if args.check_only:
        _, _, scenes, _ = load_scenes(plan, args.scene)
        print(json.dumps({"scenes": [s["sceneCode"] for s in scenes], "checked": True}))
        return 0
    return run_group(plan, args.group, args.scene, args.retry_failed, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
