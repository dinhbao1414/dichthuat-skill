"""SurfProxyManager local proxy pool with live connectivity probe and automatic rotation.

Enforces strict proxy-only execution for Muse2API's Chromium browser:
- Queries SurfProxyManager (/api/state) for running, online local HTTP/SOCKS5 tunnels.
- Probes each candidate end-to-end (TCP + HTTP CONNECT to muse.ai:443 for HTTP proxies)
  before assigning it to Chromium or a BrowserContext.
- Tracks failed tunnels on cooldown and rotates cleanly to another healthy tunnel.
- Raises ``ProxyUnavailableError`` whenever no verified proxy is available so Chromium
  never falls back to a direct (unproxied) connection.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import time
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from ...errors import Muse2APIError

log = logging.getLogger(__name__)


class ProxyUnavailableError(Muse2APIError):
    """Raised when proxy enforcement is active and no healthy local proxy is available."""

    status_code = 503
    error_type = "server_error"
    code = "proxy_unavailable"


@dataclass(frozen=True, slots=True)
class ProxyEndpoint:
    tunnel_id: str
    name: str
    scheme: Literal["http", "socks5"]
    host: str
    port: int
    exit_ip: str = ""
    latency_ms: float = 0.0
    username: str = ""
    password: str = ""

    @property
    def url(self) -> str:
        if self.username and self.password:
            return f"{self.scheme}://{self.username}:{self.password}@{self.host}:{self.port}"
        return f"{self.scheme}://{self.host}:{self.port}"

    @property
    def server_arg(self) -> str:
        """Value suitable for Chromium --proxy-server / Target.createBrowserContext proxyServer."""
        return f"{self.scheme}://{self.host}:{self.port}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "tunnel_id": self.tunnel_id,
            "name": self.name,
            "url": self.server_arg,
            "exit_ip": self.exit_ip,
            "latency_ms": self.latency_ms,
        }


def parse_static_proxy(raw: str) -> ProxyEndpoint:
    parsed = urlsplit(raw.strip())
    if parsed.scheme not in {"http", "socks5"} or not parsed.hostname or not parsed.port:
        raise ValueError(f"Unsupported browser_proxy URL: {raw!r} (expected http:// or socks5://host:port)")
    scheme: Literal["http", "socks5"] = "socks5" if parsed.scheme == "socks5" else "http"
    return ProxyEndpoint(
        tunnel_id=f"static:{parsed.hostname}:{parsed.port}",
        name="static-browser-proxy",
        scheme=scheme,
        host=parsed.hostname,
        port=parsed.port,
        username=parsed.username or "",
        password=parsed.password or "",
    )


class SurfProxyPool:
    """Manages local proxies exposed by SurfProxyManager (http://127.0.0.1:8686)."""

    def __init__(
        self,
        base_url: str,
        *,
        scheme: Literal["http", "socks5"] = "http",
        cooldown_s: float = 90.0,
        static_proxy: str = "",
        probe_host: str = "muse.ai",
        probe_port: int = 443,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.scheme: Literal["http", "socks5"] = scheme
        self.cooldown_s = max(5.0, cooldown_s)
        self.static_proxy = static_proxy.strip()
        self.probe_host = probe_host
        self.probe_port = probe_port
        self._failed_until: dict[str, float] = {}
        self._lock = asyncio.Lock()

    def mark_failed(self, tunnel_id: str, reason: str = "") -> None:
        until = time.monotonic() + self.cooldown_s
        self._failed_until[tunnel_id] = until
        log.warning("SurfProxy tunnel %s marked unhealthy for %.0fs (%s)",
                    tunnel_id, self.cooldown_s, reason or "error")

    def _in_cooldown(self, tunnel_id: str) -> bool:
        now = time.monotonic()
        until = self._failed_until.get(tunnel_id, 0.0)
        if until <= now:
            self._failed_until.pop(tunnel_id, None)
            return False
        return True

    async def fetch_candidates(self) -> list[ProxyEndpoint]:
        """Fetch running, online local proxies from SurfProxyManager /api/state."""
        if not self.base_url:
            return []
        try:
            async with httpx.AsyncClient(timeout=4.0, trust_env=False) as client:
                resp = await client.get(f"{self.base_url}/api/state")
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:  # noqa: BLE001
            log.warning("SurfProxyManager unreachable at %s: %s", self.base_url, exc)
            return []

        port_key = "http_port" if self.scheme == "http" else "socks_port"
        candidates: list[ProxyEndpoint] = []
        for t in data.get("tunnels", []):
            if not t.get("running") or t.get("status") != "online":
                continue
            port = t.get(port_key)
            if not isinstance(port, int) or port <= 0:
                continue
            bind = (t.get("bind") or "127.0.0.1").strip()
            host = "127.0.0.1" if bind in {"", "0.0.0.0", "::"} else bind
            latency = t.get("latency")
            lat_ms = float(latency) if isinstance(latency, (int, float)) and latency >= 0 else 9999.0
            candidates.append(
                ProxyEndpoint(
                    tunnel_id=str(t.get("id") or f"{host}:{port}"),
                    name=str(t.get("name") or f"tunnel-{port}"),
                    scheme=self.scheme,
                    host=host,
                    port=port,
                    exit_ip=str(t.get("ip") or ""),
                    latency_ms=lat_ms,
                    username=str(t.get("username") or ""),
                    password=str(t.get("password") or ""),
                )
            )
        candidates.sort(key=lambda ep: (self._in_cooldown(ep.tunnel_id), ep.latency_ms, ep.port))
        return candidates

    async def probe(self, endpoint: ProxyEndpoint, *, timeout: float = 4.5) -> bool:
        """Verify the local proxy port accepts connections (and HTTP CONNECT reaches muse.ai:443)."""
        writer: asyncio.StreamWriter | None = None
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(endpoint.host, endpoint.port),
                timeout=min(2.5, timeout),
            )
            if endpoint.scheme == "http":
                req = (
                    f"CONNECT {self.probe_host}:{self.probe_port} HTTP/1.1\r\n"
                    f"Host: {self.probe_host}:{self.probe_port}\r\n"
                    "Proxy-Connection: Keep-Alive\r\n\r\n"
                ).encode("ascii")
                writer.write(req)
                await asyncio.wait_for(writer.drain(), timeout=2.0)
                status_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
                ok = b" 200 " in status_line or status_line.startswith((b"HTTP/1.1 200", b"HTTP/1.0 200"))
                if not ok:
                    log.debug("Proxy %s CONNECT probe rejected: %r", endpoint.server_arg, status_line[:80])
                return ok
            # SOCKS5 minimal greeting probe: VER=5, NMETHODS=1, METHOD=0 (no auth)
            writer.write(b"\x05\x01\x00")
            await asyncio.wait_for(writer.drain(), timeout=2.0)
            reply = await asyncio.wait_for(reader.readexactly(2), timeout=timeout)
            return reply[0] == 5 and reply[1] != 0xFF
        except Exception as exc:  # noqa: BLE001
            log.debug("Proxy %s probe failed: %s", endpoint.server_arg, exc)
            return False
        finally:
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:  # noqa: BLE001
                    pass

    async def pick_proxy(
        self,
        *,
        exclude_ids: set[str] | None = None,
        prefer_unused: set[str] | None = None,
    ) -> ProxyEndpoint:
        """Return a verified healthy local proxy or raise ProxyUnavailableError."""
        async with self._lock:
            excluded = exclude_ids or set()
            in_use = prefer_unused or set()

            candidates = await self.fetch_candidates()
            if self.static_proxy:
                static_ep = parse_static_proxy(self.static_proxy)
                if static_ep.tunnel_id not in {c.tunnel_id for c in candidates}:
                    candidates.insert(0, static_ep)

            if not candidates:
                raise ProxyUnavailableError(
                    f"No online local proxy found from SurfProxyManager ({self.base_url}). "
                    "Start SurfProxyManager and enable at least one tunnel before generating images."
                )

            # Prefer non-excluded, non-cooled-down, unused tunnels first
            ordered = [c for c in candidates if c.tunnel_id not in excluded]
            ordered.sort(
                key=lambda ep: (
                    self._in_cooldown(ep.tunnel_id),
                    ep.tunnel_id in in_use,
                    ep.latency_ms,
                    ep.port,
                )
            )
            for ep in ordered:
                if await self.probe(ep):
                    log.info(
                        "Selected SurfProxy %s (%s, exit_ip=%s, latency=%.0fms)",
                        ep.server_arg, ep.name, ep.exit_ip or "?", ep.latency_ms,
                    )
                    return ep
                self.mark_failed(ep.tunnel_id, "CONNECT probe failed")

            raise ProxyUnavailableError(
                f"All {len(ordered)} SurfProxyManager local proxy candidate(s) failed connectivity probe "
                f"(excluded={len(excluded)}). Refusing to generate images without a working proxy."
            )
