import base64
import json
import os
import tempfile
import unittest
from pathlib import Path

from piavpn import (
    PIAAuthError,
    PIAVPNClient,
    build_wireguard_config,
    config_filename,
    generate_wireguard_keypair,
    normalize_regions,
    protect_secret,
    unprotect_secret,
    x25519,
)


class FakeResponse:
    def __init__(self, payload, raw_suffix=""):
        text = payload if isinstance(payload, str) else json.dumps(payload)
        self.payload = (text + raw_suffix).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self.payload


class TokenAndCatalogOpener:
    def __init__(self, token="pia-token-123", catalog=None):
        self.token = token
        self.catalog = catalog
        self.requests = []

    def __call__(self, request, timeout=0):
        self.requests.append(request)
        if "/api/client/v2/token" in request.full_url:
            return FakeResponse({"token": self.token})
        if "/vpninfo/servers/v6" in request.full_url:
            return FakeResponse(self.catalog, raw_suffix="\n\nfake-rsa-signature==")
        raise AssertionError(f"Unexpected URL: {request.full_url}")


def sample_serverlist():
    return {
        "groups": {
            "wg": [{"name": "wireguard", "ports": [1337]}],
        },
        "regions": [
            {
                "id": "sg",
                "name": "Singapore",
                "country": "SG",
                "dns": "singapore.pvt.site",
                "port_forward": True,
                "geo": False,
                "offline": False,
                "servers": {
                    "wg": [
                        {"ip": "185.150.0.132", "cn": "Server-10881-2a"},
                        {"ip": "185.150.0.46", "cn": "Server-10878-2a"},
                    ],
                },
            },
            {
                "id": "us_alaska-pf",
                "name": "US Alaska",
                "country": "US",
                "dns": "us-alaska.pvt.site",
                "port_forward": False,
                "geo": True,
                "offline": False,
                "servers": {
                    "wg": [
                        {"ip": "151.240.111.55", "cn": "Server-12297-3a"},
                    ],
                },
            },
            {
                "id": "offline_region",
                "name": "Offline",
                "country": "XX",
                "offline": True,
                "servers": {
                    "wg": [{"ip": "198.51.100.99", "cn": "Server-off"}],
                },
            },
        ],
    }


class PIAVPNTests(unittest.TestCase):
    def test_x25519_matches_rfc7748_test_vector(self):
        alice_priv = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
        basepoint = (9).to_bytes(32, "little")
        alice_pub = x25519(alice_priv, basepoint).hex()
        self.assertEqual(
            alice_pub,
            "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a",
        )

    def test_generate_wireguard_keypair_returns_valid_32byte_keys(self):
        priv_b64, pub_b64 = generate_wireguard_keypair()
        priv = base64.b64decode(priv_b64)
        pub = base64.b64decode(pub_b64)
        self.assertEqual(len(priv), 32)
        self.assertEqual(len(pub), 32)
        self.assertEqual(x25519(priv, (9).to_bytes(32, "little")), pub)

    def test_normalize_regions_extracts_online_wg_servers_with_country_names(self):
        servers = normalize_regions(sample_serverlist())
        self.assertEqual(len(servers), 3)
        sg = [s for s in servers if s["region_id"] == "sg"]
        self.assertEqual(len(sg), 2)
        self.assertEqual(sg[0]["country"], "Singapore")
        self.assertEqual(sg[0]["country_code"], "SG")
        self.assertTrue(sg[0]["port_forward"])
        self.assertFalse(sg[0]["geo"])
        self.assertEqual(sg[0]["port"], 1337)
        us = next(s for s in servers if s["region_id"] == "us_alaska-pf")
        self.assertEqual(us["country"], "United States")
        self.assertEqual(us["name"], "US Alaska")
        self.assertTrue(us["geo"])

    def test_config_filename_is_stable_and_safe(self):
        server = normalize_regions(sample_serverlist())[0]
        fname = config_filename(server)
        self.assertTrue(fname.startswith("pia-sg-"))
        self.assertTrue(fname.endswith(".conf"))
        self.assertNotIn(":", fname)

    def test_build_wireguard_config_contains_required_pia_fields(self):
        reg = {
            "status": "OK",
            "server_key": "server-pub-key=",
            "server_port": 1337,
            "server_ip": "185.150.0.132",
            "peer_ip": "10.187.0.8",
            "dns_servers": ["10.0.0.243", "10.0.0.242"],
        }
        text = build_wireguard_config(reg, "client-private-key=", keepalive=25)
        self.assertIn("Address = 10.187.0.8/32", text)
        self.assertIn("PrivateKey = client-private-key=", text)
        self.assertIn("DNS = 10.0.0.243, 10.0.0.242", text)
        self.assertIn("PublicKey = server-pub-key=", text)
        self.assertIn("Endpoint = 185.150.0.132:1337", text)
        self.assertIn("PersistentKeepalive = 25", text)

    def test_fetch_token_and_catalog(self):
        opener = TokenAndCatalogOpener(token="tok-xyz", catalog=sample_serverlist())
        client = PIAVPNClient(opener=opener)
        self.assertEqual(client.fetch_token("p1234567", "secret-pass"), "tok-xyz")
        body = opener.requests[0].data.decode("utf-8")
        self.assertIn("username=p1234567", body)
        self.assertIn("password=secret-pass", body)
        catalog = client.fetch_catalog()
        self.assertEqual(len(catalog), 3)

    def test_register_wireguard_parses_ok_and_raises_auth_error_on_401(self):
        server = normalize_regions(sample_serverlist())[0]
        calls = []

        def fake_add_key(ip, port, cn, token, pubkey, timeout=15):
            calls.append((ip, port, cn, token, pubkey))
            if token == "expired":
                return 401, json.dumps({"status": "ERROR", "message": "Invalid token"})
            return 200, json.dumps({
                "status": "OK",
                "server_key": "srv-key=",
                "server_port": 1337,
                "server_ip": ip,
                "peer_ip": "10.187.0.9",
                "dns_servers": ["10.0.0.243"],
            })

        client = PIAVPNClient(add_key_fn=fake_add_key)
        with self.assertRaises(PIAAuthError):
            client.register_wireguard(server, "expired")

        reg, priv = client.register_wireguard(server, "valid-tok")
        self.assertEqual(reg["peer_ip"], "10.187.0.9")
        self.assertTrue(priv)
        self.assertEqual(calls[-1][0], server["ip"])
        self.assertEqual(calls[-1][2], server["cn"])

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI is required")
    def test_secret_roundtrip_uses_protected_blob(self):
        secret = "pia-pass-秘密"
        blob = protect_secret(secret)
        self.assertTrue(blob)
        self.assertNotIn(secret, blob)
        self.assertEqual(unprotect_secret(blob), secret)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI is required")
    def test_manager_loads_persisted_piavpn_catalog_and_ignores_unknown_provider(self):
        import app

        previous = app.STATE_FILE
        try:
            with tempfile.TemporaryDirectory() as folder:
                state_file = Path(folder) / "state.json"
                catalog = normalize_regions(sample_serverlist())
                state_file.write_text(json.dumps({
                    "settings": {"pia_autostart_limit": 15, "legacy_setting": 99},
                    "tunnels": [
                        {"id": "legacy", "name": "Old provider", "provider": "legacy_vpn", "confs": ["old.conf"]},
                    ],
                    "piavpn": {
                        "catalog": catalog,
                        "username": protect_secret("p1234567"),
                        "password": protect_secret("pass-123"),
                        "token": protect_secret("tok-123"),
                        "token_at": 1000,
                        "synced_at": 123,
                    },
                }), encoding="utf-8")
                app.STATE_FILE = str(state_file)
                manager = app.Manager()
                self.assertEqual(len(manager.pia_catalog), 3)
                self.assertEqual(manager.pia_username, "p1234567")
                self.assertEqual(manager.pia_password, "pass-123")
                self.assertEqual(manager.pia_token, "tok-123")
                self.assertEqual(manager.pia_synced_at, 123)
                self.assertEqual(manager.settings["pia_autostart_limit"], 15)
                self.assertNotIn("legacy_setting", manager.settings)
                self.assertNotIn("legacy", manager.tunnels)
        finally:
            app.STATE_FILE = previous

    def test_manager_quarantines_failed_piavpn_server(self):
        import app

        previous = app.STATE_FILE
        try:
            with tempfile.TemporaryDirectory() as folder:
                app.STATE_FILE = str(Path(folder) / "state.json")
                manager = app.Manager()
                manager.tunnels = {
                    "tid": {
                        "id": "tid",
                        "name": "PIA Singapore",
                        "confs": ["pia-sg-185_150_0_132.conf"],
                        "socks_port": 21001,
                        "http_port": 31001,
                        "bind": "127.0.0.1",
                        "username": "",
                        "password": "",
                        "rotate_minutes": 0,
                        "random_server": True,
                        "enabled": True,
                        "provider": "piavpn",
                        "pia_server_id": "sg:185.150.0.132",
                    }
                }
                manager.rt = {"tid": app.Runtime()}
                manager.quarantine_piavpn("tid", "handshake failed")
                self.assertIn("sg:185.150.0.132", manager.pia_blocked_ids)
                self.assertFalse(manager.tunnels["tid"]["enabled"])
                self.assertEqual(manager.rt["tid"].status, "error")
        finally:
            app.STATE_FILE = previous

    def test_pia_autostart_limit_keeps_non_pia_and_first_pia_tunnels(self):
        import app

        tunnels = {
            "surf": {"enabled": True, "provider": "surfshark"},
            "p1": {"enabled": True, "provider": "piavpn"},
            "p2": {"enabled": True, "provider": "piavpn"},
            "p3": {"enabled": True, "provider": "piavpn"},
            "off": {"enabled": False, "provider": "piavpn"},
        }
        self.assertEqual(app.pia_autostart_ids(tunnels, 2), ["surf", "p1", "p2"])

    def test_manager_refreshes_expired_pia_token_on_register(self):
        import app

        previous = app.STATE_FILE
        try:
            with tempfile.TemporaryDirectory() as folder:
                app.STATE_FILE = str(Path(folder) / "state.json")
                manager = app.Manager()
                manager.pia_username = "p1234567"
                manager.pia_password = "secret"
                manager.pia_token = "stale-token"
                manager.pia_token_at = int(app.now())

                seen_tokens = []

                class MockClient:
                    def fetch_token(self, user, pw):
                        return "fresh-token"

                    def register_wireguard(self, server, token):
                        seen_tokens.append(token)
                        if token == "stale-token":
                            raise PIAAuthError("expired")
                        return {"status": "OK", "server_key": "k=", "server_ip": server["ip"], "server_port": 1337, "peer_ip": "10.0.0.2"}, "priv="

                server = normalize_regions(sample_serverlist())[0]
                reg, priv = manager._pia_register_server(server, client=MockClient())
                self.assertEqual(seen_tokens, ["stale-token", "fresh-token"])
                self.assertEqual(manager.pia_token, "fresh-token")
                self.assertEqual(reg["peer_ip"], "10.0.0.2")
                self.assertEqual(priv, "priv=")
        finally:
            app.STATE_FILE = previous


if __name__ == "__main__":
    unittest.main()
