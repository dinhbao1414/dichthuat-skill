"""Submit or resume groups of Muse2API illustrated scenes (OpenAI-compatible /v1/images/generations).

Several plans may be given at once; they share one pool of parallel jobs so a slow
scene in one episode never holds up the next. Each scene has its own timeout: a
straggler is cancelled and resubmitted, and refused or failed scenes are retried.
"""

import argparse
import base64
import concurrent.futures
from hashlib import sha256
import io
import json
import mimetypes
import os
from pathlib import Path
import re
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from PIL import Image, ImageOps

from illustrated_timeline import read, write

DEFAULT_BASE_URL = "http://127.0.0.1:18610/v1"
DEFAULT_SURF_PROXY_URL = "http://127.0.0.1:8686"
DEFAULT_CONCURRENCY = 16  # 4 accounts x MUSE2API_ACCOUNT_MAX_CONCURRENCY=4
REPO_MUSE_ROOT = Path(__file__).resolve().parent.parent / "muse2api"
DEFAULT_MUSE_ROOT = Path(r"C:\Users\thedu\Downloads\Museapi\muse2api")
TERMINAL = {"succeeded", "failed", "canceled"}
DEFAULT_SCENE_TIMEOUT = 360  # seconds per attempt before cancel + resubmit
DEFAULT_ATTEMPTS = 3
FATAL_MARKERS = ("quota", "HTTP 401", "HTTP 403", "unauthorized")
GATE = threading.BoundedSemaphore(DEFAULT_CONCURRENCY)  # shared across plans


def get_surf_proxy_url() -> str:
    return os.environ.get("MUSE2API_SURF_PROXY_URL", DEFAULT_SURF_PROXY_URL).strip().rstrip("/")


def verify_proxy_ready() -> dict:
    """Strictly verify SurfProxyManager has online proxies AND Muse2API Chromium is proxy-bound."""
    surf_url = get_surf_proxy_url()
    req = Request(f"{surf_url}/api/state", headers={"Accept": "application/json"})
    try:
        with _opener_for(f"{surf_url}/api/state").open(req, timeout=5) as resp:
            surf_state = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            f"SurfProxyManager unreachable at {surf_url}. Refusing to generate images without local proxy: {exc}"
        ) from exc

    online = [
        t for t in surf_state.get("tunnels", [])
        if t.get("running") and t.get("status") == "online" and int(t.get("http_port") or 0) > 0
    ]
    if not online:
        raise RuntimeError(
            f"SurfProxyManager ({surf_url}) has 0 online local proxies. "
            "Refusing to generate images without proxy."
        )

    base = get_base_url()
    root_url = base[:-3] if base.endswith("/v1") else base
    ready_url = f"{root_url}/readyz"
    try:
        with _opener_for(ready_url).open(Request(ready_url, headers={"Accept": "application/json"}), timeout=10) as resp:
            ready = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Muse2API /readyz unreachable at {ready_url}: {exc}") from exc

    driver = ready.get("driver") or {}
    if not driver.get("proxy_required", False):
        raise RuntimeError(
            "Muse2API is running with MUSE2API_SURF_PROXY_REQUIRED=false. "
            "Restart Muse2API with strict proxy enforcement enabled."
        )
    if not driver.get("proxy_ok", False) or not driver.get("browser_proxy"):
        raise RuntimeError(
            f"Muse2API Chromium has no verified active proxy ({driver.get('proxy_error') or 'proxy_ok=False'}). "
            "Refusing to generate images without proxy."
        )
    return {
        "surf_online_tunnels": len(online),
        "browser_proxy": driver.get("browser_proxy"),
        "account_proxies": driver.get("account_proxies") or {},
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_base_url() -> str:
    raw = os.environ.get("MUSE2API_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid MUSE2API_BASE_URL: {raw}")
    return raw


def get_api_key() -> str:
    key = os.environ.get("MUSE2API_API_KEY", "").strip()
    if key:
        return key
    candidates = []
    if os.environ.get("MUSE2API_ROOT"):
        candidates.append(Path(os.environ["MUSE2API_ROOT"]))
    candidates.extend([REPO_MUSE_ROOT, DEFAULT_MUSE_ROOT])
    for muse_root in candidates:
        key_file = muse_root / "data" / "api_key"
        if key_file.is_file():
            text = key_file.read_text(encoding="utf-8").strip()
            if text:
                return text
        env_file = muse_root / ".env"
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line.startswith("MUSE2API_API_KEY="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if val:
                        return val
    raise RuntimeError(
        "Missing MUSE2API_API_KEY (set env var or ensure muse2api/data/api_key exists)."
    )


def _opener_for(url: str):
    host = (urlsplit(url).hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return build_opener(NoRedirect(), ProxyHandler({}))
    return build_opener(NoRedirect())


def call(method: str, route: str, payload: dict | None = None) -> dict:
    base = get_base_url()
    url = f"{base}{route}"
    key = get_api_key()
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    opener = _opener_for(url)
    try:
        with opener.open(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Muse2API {method} {route}: HTTP {exc.code}: {body[:300]}") from exc


def download_image(url: str, target: Path) -> None:
    key = get_api_key()
    req = Request(url, headers={"Authorization": f"Bearer {key}"})
    opener = _opener_for(url)
    with opener.open(req, timeout=60) as resp:
        raw = resp.read()
    with Image.open(io.BytesIO(raw)) as image:
        upright = ImageOps.exif_transpose(image)
        if upright.width < 1920:
            raise ValueError(f"Low-resolution image for {target.name}: "
                             f"{upright.width}x{upright.height} (thumbnail, not HD)")
        if abs(upright.width / upright.height / (16 / 9) - 1) > 0.04:
            raise ValueError(
                f"Expected 16:9 image for {target.name}, got {upright.width}x{upright.height}"
            )
        temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        try:
            upright.convert("RGB").save(temp, "PNG")
        except Exception:
            temp.unlink(missing_ok=True)
            raise
        temp.replace(target)


def encode_data_url(path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(path))
    if not mime or not mime.startswith("image/"):
        mime = "image/png"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def local_file(base: Path, name: str) -> Path:
    path = (base / name).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise FileNotFoundError(
            f"Episode file missing or outside episode folder: {name}"
        )
    return path


def load_scenes(path: Path, selected: list[str]):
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
        if len(refs) > 4:
            raise ValueError(f"Muse2API supports at most 4 reference images per scene ({code})")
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
            {"sceneCode": code, "prompt": prompt, "refImages": [str(p) for p in paths],
             "textPrompt": prompts[code].strip()}
        )
    if not scenes or (selected and len(scenes) != len(selected)):
        raise ValueError("Select known scene IDs once each")

    model = plan.get("muse_model", "muse-image")
    # Client-side parallel jobs. muse2api runs MUSE2API_ACCOUNT_MAX_CONCURRENCY (4)
    # tabs per account, so default to 4 accounts x 4 instead of 1 job per account.
    concurrency = plan.get("concurrency", DEFAULT_CONCURRENCY)
    if not isinstance(concurrency, int) or concurrency < 1:
        raise ValueError("Concurrency must be a positive integer")
    payload = {
        "model": model,
        "size": "16:9",
        "n": 1,
        "response_format": "url",
        "async": True,
    }
    signature = sha256(
        json.dumps([payload, [{k: v for k, v in sc.items() if k != "textPrompt"} for sc in scenes],
                    ref_hashes], sort_keys=True).encode()
    ).hexdigest()
    return payload, concurrency, scenes, signature


def store_receipt(path: Path, state: dict) -> None:
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    write(temp, state)
    temp.replace(path)


def cancel_task(task_id: str) -> None:
    """Best effort: stop a straggling task so its browser tab is freed."""
    root = re.sub(r"/v1/?$", "", get_base_url())
    url = f"{root}/admin/tasks/{task_id}/cancel"
    req = Request(url, data=b"", method="POST",
                  headers={"Authorization": f"Bearer {get_api_key()}"})
    try:
        with _opener_for(url).open(req, timeout=15) as resp:
            resp.read()
    except Exception:
        pass


def submit_once(scene: dict, payload: dict, art: Path, limit: float) -> tuple[str | None, str | None]:
    task = call("POST", "/images/generations", payload)
    task_id = task["id"]
    while task.get("status") in {"queued", "running"}:
        if time.monotonic() >= limit:
            cancel_task(task_id)
            return task_id, "Timeout waiting for Muse2API task (cancelled, will resubmit)"
        time.sleep(2.0)
        try:
            task = call("GET", f"/images/generations/{task_id}")
        except (OSError, TimeoutError):
            continue  # transient poll failure; keep polling until the limit
    if task.get("status") != "succeeded":
        return task_id, str(task.get("error") or f"status={task.get('status')}")
    data = (task.get("result") or {}).get("data") or []
    if not data or not data[0].get("url"):
        return task_id, "Succeeded response missing image url"
    download_image(data[0]["url"], art / f"scene-{scene['sceneCode']}.png")
    return task_id, None


def generate_scene(scene: dict, base_payload: dict, art: Path, deadline: float,
                   scene_timeout: int, attempts: int) -> tuple[str, str | None, str | None]:
    code = scene["sceneCode"]
    payload = {**base_payload, "prompt": scene["prompt"]}
    if scene["refImages"]:
        payload["image"] = [encode_data_url(Path(p)) for p in scene["refImages"]]
    # muse.ai sometimes refuses to edit from a reference image yet draws the same
    # shot from text alone. After repeated refusals, the last attempt drops the
    # references; the prompt already spells out each character's hair and outfit.
    text_only = {**base_payload, "prompt": scene.get("textPrompt", scene["prompt"])}
    refusals = 0
    last_tid, err = None, None
    for attempt in range(1, attempts + 1):
        if time.monotonic() >= deadline:
            return code, last_tid, err or "Group deadline reached"
        use = payload
        if "image" in payload and attempt == attempts and attempts > 1 and refusals >= 1:
            use = text_only
            print(f"[{art.parent.name} scene {code}] last attempt without reference images",
                  file=sys.stderr, flush=True)
        with GATE:
            limit = min(deadline, time.monotonic() + scene_timeout)
            try:
                tid, err = submit_once(scene, use, art, limit)
            except Exception as exc:  # one bad HTTP call must not sink the whole run
                tid, err = None, f"{type(exc).__name__}: {exc}"
        last_tid = tid or last_tid
        if err is None:
            return code, last_tid, None
        print(f"[{art.parent.name} scene {code}] attempt {attempt}/{attempts}: {err[:160]}",
              file=sys.stderr, flush=True)
        if any(m.lower() in err.lower() for m in FATAL_MARKERS):
            break
        if "upstream_refused" in err or "text only" in err:
            refusals += 1
        time.sleep(3.0)
    return code, last_tid, err


def process_group(
    receipt: Path,
    art: Path,
    payload: dict,
    concurrency: int,
    scenes: list[dict],
    signature: str,
    retry: bool,
    timeout: int,
    scene_timeout: int = DEFAULT_SCENE_TIMEOUT,
    attempts: int = DEFAULT_ATTEMPTS,
) -> int:
    ids = [s["sceneCode"] for s in scenes]
    previous = read(receipt) if receipt.is_file() else None
    if previous and previous.get("signature") != signature:
        raise ValueError("The group plan changed. Use a new group for revised scenes.")
    saved = set(previous.get("saved", [])) if previous else set()
    saved = {code for code in saved if (art / f"scene-{code}.png").is_file()}
    if saved == set(ids):
        print(json.dumps({"group": receipt.stem, "saved": sorted(saved), "reused": True}))
        return 0
    if previous and not retry:
        # Resume: check any prior in-flight task_ids first
        for code, tid in (previous.get("tasks") or {}).items():
            if code in saved or not tid:
                continue
            try:
                task = call("GET", f"/images/generations/{tid}")
                if task.get("status") == "succeeded":
                    data = (task.get("result") or {}).get("data") or []
                    if data and data[0].get("url"):
                        download_image(data[0]["url"], art / f"scene-{code}.png")
                        saved.add(code)
            except Exception:
                pass
        if saved == set(ids):
            previous["saved"] = sorted(saved)
            store_receipt(receipt, previous)
            print(json.dumps({"group": receipt.stem, "saved": sorted(saved), "reused": True}))
            return 0

    remaining = [s for s in scenes if s["sceneCode"] not in saved]
    verify_proxy_ready()
    t0 = time.monotonic()
    deadline = t0 + timeout
    tasks_map = dict(previous.get("tasks", {})) if previous else {}
    errors = {}

    state = {
        "backend": "muse2api",
        "signature": signature,
        "active": [s["sceneCode"] for s in remaining],
        "saved": sorted(saved),
        "tasks": tasks_map,
        "started_at_unix": time.time(),
    }
    store_receipt(receipt, state)

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(concurrency, len(remaining))) as pool:
        futs = [pool.submit(generate_scene, sc, payload, art, deadline, scene_timeout, attempts)
                for sc in remaining]
        for fut in concurrent.futures.as_completed(futs):
            code, tid, err = fut.result()
            if tid:
                tasks_map[code] = tid
            if err is None and (art / f"scene-{code}.png").is_file():
                saved.add(code)
            else:
                errors[code] = err or "unknown error"

    elapsed = round(time.monotonic() - t0, 3)
    state["saved"] = sorted(saved)
    state["tasks"] = tasks_map
    state["errors"] = errors
    state["elapsed_seconds"] = elapsed
    store_receipt(receipt, state)

    missing = sorted(set(ids) - saved)
    print(
        json.dumps(
            {
                "backend": "muse2api",
                "episode": art.parent.name,
                "group": receipt.stem,
                "status": "completed" if not missing else "partial",
                "saved": sorted(saved),
                "missing": missing,
                "errors": errors,
                "elapsed_seconds": elapsed,
            }
        )
    )
    return 0 if not missing else 2


def run_group(plan: Path, group: str, selected: list[str], retry: bool, timeout: int,
              scene_timeout: int = DEFAULT_SCENE_TIMEOUT, attempts: int = DEFAULT_ATTEMPTS) -> int:
    payload, concurrency, scenes, signature = load_scenes(plan, selected)
    art = plan.parent / "illustrations-dg"
    jobs = art / "dg-jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    receipt = jobs / f"{group}.json"
    lock = jobs / f"{group}.lock"
    lock.touch(exist_ok=False)
    try:
        return process_group(
            receipt, art, payload, concurrency, scenes, signature, retry, timeout,
            scene_timeout, attempts,
        )
    finally:
        lock.unlink(missing_ok=True)


def run_plans(plans: list[Path], args) -> int:
    """Run every plan at once; GATE caps the total in-flight jobs across them."""
    global GATE
    width = args.concurrency or max(load_scenes(p, args.scene)[1] for p in plans)
    GATE = threading.BoundedSemaphore(width)
    codes: dict[Path, int] = {}

    def one(plan: Path) -> None:
        try:
            codes[plan] = run_group(plan, args.group, args.scene, args.retry_failed,
                                    args.timeout, args.scene_timeout, args.attempts)
        except Exception as exc:
            print(json.dumps({"episode": plan.parent.name, "status": "error",
                              "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
            codes[plan] = 1

    threads = [threading.Thread(target=one, args=(p,)) for p in plans]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return max(codes.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, nargs="*")
    parser.add_argument("--group", default="main")
    parser.add_argument("--scene", action="append", default=[])
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--timeout", type=int, default=3600,
                        help="Overall seconds per plan (all attempts included)")
    parser.add_argument("--scene-timeout", type=int, default=DEFAULT_SCENE_TIMEOUT,
                        help="Seconds per attempt before a scene is cancelled and resubmitted")
    parser.add_argument("--attempts", type=int, default=DEFAULT_ATTEMPTS,
                        help="Tries per scene (refusals, errors and timeouts are retried)")
    parser.add_argument("--concurrency", type=int, default=0,
                        help="Total parallel jobs across all plans (default: plan value)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--health", action="store_true")
    mode.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if args.health:
        call("GET", "/models")
        proxy_info = verify_proxy_ready()
        print(json.dumps({"muse2api": "reachable", "proxy_enforced": True, **proxy_info}, ensure_ascii=False))
        return 0
    if (
        not args.plan
        or not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", args.group)
        or args.timeout < 1
        or args.scene_timeout < 30
        or args.attempts < 1
        or args.concurrency < 0
        or (args.scene and len(args.plan) > 1)
    ):
        parser.error("Plans, a valid group name, positive timeouts/attempts are required "
                     "(--scene works with a single plan only)")
    plans = [p.resolve() for p in args.plan]
    if args.check_only:
        for plan in plans:
            _, _, scenes, _ = load_scenes(plan, args.scene)
            print(json.dumps({"episode": plan.parent.name,
                              "scenes": [s["sceneCode"] for s in scenes], "checked": True},
                             ensure_ascii=False))
        return 0
    return run_plans(plans, args)


if __name__ == "__main__":
    raise SystemExit(main())
