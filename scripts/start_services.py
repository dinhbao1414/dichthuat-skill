"""Start and verify SurfProxyManager + Muse2API (strict local proxy mode) + VOICEVOX check.

Usage:
  python -X utf8 scripts/start_services.py            # Start SurfProxyManager + Muse2API and verify proxy
  python -X utf8 scripts/start_services.py --status   # Print current status without launching
  python -X utf8 scripts/start_services.py --stop     # Stop Muse2API (releases Chromium RAM)
  python -X utf8 scripts/start_services.py --proxies 40001,40002
      # Use these local HTTP proxies instead of SurfProxyManager. Commands that make images
      # then need MUSE2API_SURF_PROXY_URL=http://127.0.0.1:18686 (make_series.py sets it).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent.parent
SURF_DIR = ROOT / "SurfProxyManager"
MUSE_DIR = ROOT / "muse2api"
SURF_URL = os.environ.get("MUSE2API_SURF_PROXY_URL", "http://127.0.0.1:8686").rstrip("/")
MUSE_URL = os.environ.get("MUSE2API_BASE_URL", "http://127.0.0.1:18610/v1").rstrip("/")
MUSE_ROOT_URL = MUSE_URL[:-3] if MUSE_URL.endswith("/v1") else MUSE_URL
VOICEVOX_URL = "http://127.0.0.1:50021/version"
PROXY_LIST_PORT = 18686
PID_FILE = ROOT / "output" / ".services-pids.json"

OPENER = build_opener(ProxyHandler({}))


def http_json(method: str, url: str, payload: dict | None = None, timeout: float = 5.0) -> dict | None:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, method=method, headers=headers)
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            return json.loads(raw) if raw else {}
    except Exception:
        return None


def probe_http_connect(host: str, port: int, target_host: str = "muse.ai", target_port: int = 443, timeout: float = 4.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=min(2.5, timeout)) as sock:
            sock.settimeout(timeout)
            sock.sendall(
                f"CONNECT {target_host}:{target_port} HTTP/1.1\r\n"
                f"Host: {target_host}:{target_port}\r\n"
                "Proxy-Connection: Keep-Alive\r\n\r\n".encode("ascii")
            )
            line = sock.recv(128)
            return b" 200 " in line or line.startswith((b"HTTP/1.1 200", b"HTTP/1.0 200"))
    except OSError:
        return False


def get_online_proxies() -> list[dict]:
    st = http_json("GET", f"{SURF_URL}/api/state", timeout=4.0)
    if not st:
        return []
    out = []
    for t in st.get("tunnels", []):
        if t.get("running") and t.get("status") == "online" and int(t.get("http_port") or 0) > 0:
            bind = (t.get("bind") or "127.0.0.1").strip()
            host = "127.0.0.1" if bind in {"", "0.0.0.0", "::"} else bind
            out.append({
                "id": t.get("id"),
                "name": t.get("name"),
                "host": host,
                "http_port": int(t["http_port"]),
                "socks_port": int(t.get("socks_port") or 0),
                "ip": t.get("ip") or "",
                "latency": t.get("latency") or 9999,
            })
    out.sort(key=lambda x: x["latency"])
    return out


def spawn_detached(cmd: list[str], cwd: Path, log_path: Path, env: dict[str, str]) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_f = log_path.open("ab")
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=log_f,
        stderr=log_f,
        stdin=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )
    return proc.pid


def save_pid(key: str, pid: int) -> None:
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(PID_FILE.read_text(encoding="utf-8")) if PID_FILE.is_file() else {}
    data[key] = pid
    PID_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        env.pop(k, None)
    return env


def ensure_surf_proxy(timeout_s: int = 35) -> list[dict]:
    st = http_json("GET", f"{SURF_URL}/api/state", timeout=3.0)
    if st is None:
        app_py = SURF_DIR / "app.py"
        if not app_py.is_file():
            raise RuntimeError(f"SurfProxyManager not found at {app_py}")
        env = clean_env()
        pid = spawn_detached(
            [sys.executable, "-X", "utf8", str(app_py)],
            cwd=SURF_DIR,
            log_path=SURF_DIR / "data" / "logs" / "launcher.log",
            env=env,
        )
        save_pid("surf_proxy", pid)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            st = http_json("GET", f"{SURF_URL}/api/state", timeout=2.0)
            if st is not None:
                break
            time.sleep(0.5)
        if st is None:
            raise RuntimeError(f"SurfProxyManager failed to start on {SURF_URL}")

    online = get_online_proxies()
    if not online:
        tunnels = st.get("tunnels", [])
        ids = [t["id"] for t in tunnels if t.get("id") and t.get("enabled", True)]
        if ids:
            http_json("POST", f"{SURF_URL}/api/bulk", {"action": "start", "ids": ids}, timeout=10.0)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            online = get_online_proxies()
            if online:
                break
            time.sleep(1.5)

    verified = [p for p in online if probe_http_connect(p["host"], p["http_port"])]
    if not verified:
        raise RuntimeError(
            f"No healthy SurfProxyManager local proxy passed CONNECT muse.ai:443 check "
            f"(online={len(online)}). Refusing to start Muse2API without working proxy."
        )
    return verified


def use_proxy_list(ports: list[int]) -> None:
    """Point this run at a fixed list of local proxies, serving the list if needed."""
    global SURF_URL
    SURF_URL = f"http://127.0.0.1:{PROXY_LIST_PORT}"
    current = http_json("GET", f"{SURF_URL}/api/state", timeout=2.0)
    if current is not None:
        served = sorted(t.get("http_port") for t in current.get("tunnels", []))
        if served == sorted(ports):
            return
        raise RuntimeError(f"Port {PROXY_LIST_PORT} already serves proxies {served}; run --stop first")
    save_pid("proxy_list", spawn_detached(
        [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "proxy_list.py"), *map(str, ports)],
        cwd=ROOT, log_path=PID_FILE.parent / "proxy-list.log", env=clean_env()))
    for _ in range(20):
        if http_json("GET", f"{SURF_URL}/api/state", timeout=1.0) is not None:
            return
        time.sleep(0.5)
    raise RuntimeError(f"The proxy list did not start on {SURF_URL}")


def kill_port_listeners(ports: list[int]) -> list[int]:
    killed = []
    if os.name != "nt":
        return killed
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3] == "LISTENING":
            for port in ports:
                if parts[1].endswith(f":{port}"):
                    try:
                        pid = int(parts[4])
                        if pid > 0 and pid != os.getpid():
                            pids.add(pid)
                    except ValueError:
                        pass
    for pid in sorted(pids):
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        killed.append(pid)
    if killed:
        time.sleep(1.5)
    return killed


def ensure_muse2api(timeout_s: int = 35) -> dict:
    ready = http_json("GET", f"{MUSE_ROOT_URL}/readyz", timeout=4.0)
    driver = (ready or {}).get("driver") or {}
    if ready and ready.get("ready") and driver.get("proxy_required") and driver.get("proxy_ok"):
        return ready

    # If an old/unproxied muse2api is occupying port 18610/19210, restart it cleanly in strict proxy mode.
    if ready is not None:
        kill_port_listeners([18610, 19210])

    venv_py = MUSE_DIR / ".venv" / "Scripts" / "python.exe"
    py = str(venv_py) if venv_py.is_file() else sys.executable
    if not (MUSE_DIR / "src" / "muse2api").is_dir():
        raise RuntimeError(f"Muse2API source not found at {MUSE_DIR}")

    env = clean_env()
    env["MUSE2API_SURF_PROXY_URL"] = SURF_URL
    env["MUSE2API_SURF_PROXY_REQUIRED"] = "true"
    env["MUSE2API_SURF_PROXY_SCHEME"] = "http"

    pid = spawn_detached(
        [py, "-X", "utf8", "-m", "muse2api"],
        cwd=MUSE_DIR,
        log_path=MUSE_DIR / "data" / "launcher.log",
        env=env,
    )
    save_pid("muse2api", pid)

    deadline = time.monotonic() + timeout_s
    last = None
    while time.monotonic() < deadline:
        last = http_json("GET", f"{MUSE_ROOT_URL}/readyz", timeout=4.0)
        d = (last or {}).get("driver") or {}
        if last and d.get("proxy_required") and d.get("proxy_ok"):
            return last
        time.sleep(1.0)
    raise RuntimeError(f"Muse2API did not become ready with a verified proxy: {last}")


def stop_muse2api() -> dict:
    stopped = []
    if PID_FILE.is_file():
        data = json.loads(PID_FILE.read_text(encoding="utf-8"))
        pid = data.pop("muse2api", None)
        if pid:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
            stopped.append(pid)
        # Only the proxy list started by this script, and only while it still answers.
        listed = data.pop("proxy_list", None)
        if listed and http_json("GET", f"http://127.0.0.1:{PROXY_LIST_PORT}/api/state", timeout=2.0) is not None:
            subprocess.run(["taskkill", "/PID", str(listed), "/T", "/F"], capture_output=True)
        PID_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    stopped.extend(kill_port_listeners([18610, 19210]))
    return {"stopped_muse2api_pids": sorted(set(stopped))}


def status_report() -> dict:
    online = get_online_proxies()
    ready = http_json("GET", f"{MUSE_ROOT_URL}/readyz", timeout=4.0)
    vv = http_json("GET", VOICEVOX_URL, timeout=2.0)
    return {
        "surf_proxy_url": SURF_URL,
        "surf_online_tunnels": len(online),
        "surf_sample_proxies": [f"http://{p['host']}:{p['http_port']} ({p['ip']})" for p in online[:3]],
        "muse2api_readyz": ready,
        "voicevox": vv if vv is not None else "offline",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--stop", action="store_true")
    ap.add_argument("--proxies", help="Comma-separated local HTTP proxy ports, e.g. 40001,40002")
    args = ap.parse_args()
    if args.proxies and not args.stop:
        ports = [int(p.rsplit(":", 1)[-1]) for p in args.proxies.split(",") if p.strip()]
        if args.status:
            globals()["SURF_URL"] = f"http://127.0.0.1:{PROXY_LIST_PORT}"
        else:
            use_proxy_list(ports)

    if args.status:
        print(json.dumps(status_report(), ensure_ascii=False, indent=2))
        return 0
    if args.stop:
        print(json.dumps(stop_muse2api(), ensure_ascii=False, indent=2))
        return 0

    proxies = ensure_surf_proxy()
    ready = ensure_muse2api()
    vv = http_json("GET", VOICEVOX_URL, timeout=2.0)
    print(
        json.dumps(
            {
                "ok": True,
                "surf_verified_proxies": len(proxies),
                "muse2api_ready": ready.get("ready"),
                "driver": ready.get("driver"),
                "voicevox": vv if vv is not None else "offline",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
