"""Submit or resume one group of Muse2API illustrated scenes (OpenAI-compatible /v1/images/generations)."""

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
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from PIL import Image, ImageOps

from illustrated_timeline import read, write

DEFAULT_BASE_URL = "http://127.0.0.1:18610/v1"
DEFAULT_SURF_PROXY_URL = "http://127.0.0.1:8686"
REPO_MUSE_ROOT = Path(__file__).resolve().parent.parent / "muse2api"
DEFAULT_MUSE_ROOT = Path(r"C:\Users\thedu\Downloads\Museapi\muse2api")
TERMINAL = {"succeeded", "failed", "canceled"}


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
            {"sceneCode": code, "prompt": prompt, "refImages": [str(p) for p in paths]}
        )
    if not scenes or (selected and len(scenes) != len(selected)):
        raise ValueError("Select known scene IDs once each")

    model = plan.get("muse_model", "muse-image")
    concurrency = plan.get("concurrency", 4)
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
        json.dumps([payload, concurrency, scenes, ref_hashes], sort_keys=True).encode()
    ).hexdigest()
    return payload, concurrency, scenes, signature


def store_receipt(path: Path, state: dict) -> None:
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    write(temp, state)
    temp.replace(path)


def generate_scene(scene: dict, base_payload: dict, art: Path, deadline: float) -> tuple[str, str | None, str | None]:
    code = scene["sceneCode"]
    payload = {**base_payload, "prompt": scene["prompt"]}
    if scene["refImages"]:
        payload["image"] = [encode_data_url(Path(p)) for p in scene["refImages"]]
    task = call("POST", "/images/generations", payload)
    task_id = task["id"]
    while task.get("status") in {"queued", "running"}:
        if time.monotonic() >= deadline:
            return code, task_id, "Timeout waiting for Muse2API task"
        time.sleep(2.0)
        task = call("GET", f"/images/generations/{task_id}")
    if task.get("status") != "succeeded":
        return code, task_id, str(task.get("error") or f"status={task.get('status')}")
    data = (task.get("result") or {}).get("data") or []
    if not data or not data[0].get("url"):
        return code, task_id, "Succeeded response missing image url"
    download_image(data[0]["url"], art / f"scene-{code}.png")
    return code, task_id, None


def process_group(
    receipt: Path,
    art: Path,
    payload: dict,
    concurrency: int,
    scenes: list[dict],
    signature: str,
    retry: bool,
    timeout: int,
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
        futs = [pool.submit(generate_scene, sc, payload, art, deadline) for sc in remaining]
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


def run_group(plan: Path, group: str, selected: list[str], retry: bool, timeout: int) -> int:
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
        call("GET", "/models")
        proxy_info = verify_proxy_ready()
        print(json.dumps({"muse2api": "reachable", "proxy_enforced": True, **proxy_info}, ensure_ascii=False))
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
    raise SystemExit(main())
