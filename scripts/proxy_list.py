"""Serve fixed local HTTP proxies in the /api/state format muse2api reads.

Used by start_services.py --proxies 40001,40002 when SurfProxyManager is not set up.
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ports", type=int, nargs="+", help="Local HTTP proxy ports on 127.0.0.1")
    ap.add_argument("--listen", type=int, default=18686)
    args = ap.parse_args()
    state = json.dumps({"tunnels": [
        {"id": f"p{p}", "name": f"proxy-{p}", "bind": "127.0.0.1", "http_port": p, "socks_port": 0,
         "running": True, "enabled": True, "status": "online", "ip": "", "latency": 100}
        for p in args.ports]}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path == "/api/state"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(state if ok else b"{}")

        def log_message(self, *_):
            pass

    ThreadingHTTPServer(("127.0.0.1", args.listen), Handler).serve_forever()


if __name__ == "__main__":
    main()
