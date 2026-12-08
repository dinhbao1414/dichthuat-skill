"""PIA VPN (Private Internet Access) API client, X25519 keygen, and WireGuard config helpers."""
import base64
import ctypes
import http.client
import json
import os
import re
import secrets
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request


TOKEN_URL = "https://www.privateinternetaccess.com/api/client/v2/token"
SERVERLIST_URL = "https://serverlist.piaservers.net/vpninfo/servers/v6"
DEFAULT_WG_PORT = 1337
DEFAULT_DNS = ("10.0.0.243", "10.0.0.242")
TOKEN_TTL_SECONDS = 20 * 3600  # PIA tokens expire after 24h; refresh proactively at 20h

# Official Private Internet Access RSA-4096 CA certificate (pia-foss/manual-connections)
PIA_CA_CERT = """-----BEGIN CERTIFICATE-----
MIIHqzCCBZOgAwIBAgIJAJ0u+vODZJntMA0GCSqGSIb3DQEBDQUAMIHoMQswCQYD
VQQGEwJVUzELMAkGA1UECBMCQ0ExEzARBgNVBAcTCkxvc0FuZ2VsZXMxIDAeBgNV
BAoTF1ByaXZhdGUgSW50ZXJuZXQgQWNjZXNzMSAwHgYDVQQLExdQcml2YXRlIElu
dGVybmV0IEFjY2VzczEgMB4GA1UEAxMXUHJpdmF0ZSBJbnRlcm5ldCBBY2Nlc3Mx
IDAeBgNVBCkTF1ByaXZhdGUgSW50ZXJuZXQgQWNjZXNzMS8wLQYJKoZIhvcNAQkB
FiBzZWN1cmVAcHJpdmF0ZWludGVybmV0YWNjZXNzLmNvbTAeFw0xNDA0MTcxNzQw
MzNaFw0zNDA0MTIxNzQwMzNaMIHoMQswCQYDVQQGEwJVUzELMAkGA1UECBMCQ0Ex
EzARBgNVBAcTCkxvc0FuZ2VsZXMxIDAeBgNVBAoTF1ByaXZhdGUgSW50ZXJuZXQg
QWNjZXNzMSAwHgYDVQQLExdQcml2YXRlIEludGVybmV0IEFjY2VzczEgMB4GA1UE
AxMXUHJpdmF0ZSBJbnRlcm5ldCBBY2Nlc3MxIDAeBgNVBCkTF1ByaXZhdGUgSW50
ZXJuZXQgQWNjZXNzMS8wLQYJKoZIhvcNAQkBFiBzZWN1cmVAcHJpdmF0ZWludGVy
bmV0YWNjZXNzLmNvbTCCAiIwDQYJKoZIhvcNAQEBBQADggIPADCCAgoCggIBALVk
hjumaqBbL8aSgj6xbX1QPTfTd1qHsAZd2B97m8Vw31c/2yQgZNf5qZY0+jOIHULN
De4R9TIvyBEbvnAg/OkPw8n/+ScgYOeH876VUXzjLDBnDb8DLr/+w9oVsuDeFJ9K
V2UFM1OYX0SnkHnrYAN2QLF98ESK4NCSU01h5zkcgmQ+qKSfA9Ny0/UpsKPBFqsQ
25NvjDWFhCpeqCHKUJ4Be27CDbSl7lAkBuHMPHJs8f8xPgAbHRXZOxVCpayZ2SND
fCwsnGWpWFoMGvdMbygngCn6jA/W1VSFOlRlfLuuGe7QFfDwA0jaLCxuWt/BgZyl
p7tAzYKR8lnWmtUCPm4+BtjyVDYtDCiGBD9Z4P13RFWvJHw5aapx/5W/CuvVyI7p
Kwvc2IT+KPxCUhH1XI8ca5RN3C9NoPJJf6qpg4g0rJH3aaWkoMRrYvQ+5PXXYUzj
tRHImghRGd/ydERYoAZXuGSbPkm9Y/p2X8unLcW+F0xpJD98+ZI+tzSsI99Zs5wi
jSUGYr9/j18KHFTMQ8n+1jauc5bCCegN27dPeKXNSZ5riXFL2XX6BkY68y58UaNz
meGMiUL9BOV1iV+PMb7B7PYs7oFLjAhh0EdyvfHkrh/ZV9BEhtFa7yXp8XR0J6vz
1YV9R6DYJmLjOEbhU8N0gc3tZm4Qz39lIIG6w3FDAgMBAAGjggFUMIIBUDAdBgNV
HQ4EFgQUrsRtyWJftjpdRM0+925Y6Cl08SUwggEfBgNVHSMEggEWMIIBEoAUrsRt
yWJftjpdRM0+925Y6Cl08SWhge6kgeswgegxCzAJBgNVBAYTAlVTMQswCQYDVQQI
EwJDQTETMBEGA1UEBxMKTG9zQW5nZWxlczEgMB4GA1UEChMXUHJpdmF0ZSBJbnRl
cm5ldCBBY2Nlc3MxIDAeBgNVBAsTF1ByaXZhdGUgSW50ZXJuZXQgQWNjZXNzMSAw
HgYDVQQDExdQcml2YXRlIEludGVybmV0IEFjY2VzczEgMB4GA1UEKRMXUHJpdmF0
ZSBJbnRlcm5ldCBBY2Nlc3MxLzAtBgkqhkiG9w0BCQEWIHNlY3VyZUBwcml2YXRl
aW50ZXJuZXRhY2Nlc3MuY29tggkAnS7684Nkme0wDAYDVR0TBAUwAwEB/zANBgkq
hkiG9w0BAQ0FAAOCAgEAJsfhsPk3r8kLXLxY+v+vHzbr4ufNtqnL9/1Uuf8NrsCt
pXAoyZ0YqfbkWx3NHTZ7OE9ZRhdMP/RqHQE1p4N4Sa1nZKhTKasV6KhHDqSCt/dv
Em89xWm2MVA7nyzQxVlHa9AkcBaemcXEiyT19XdpiXOP4Vhs+J1R5m8zQOxZlV1G
tF9vsXmJqWZpOVPmZ8f35BCsYPvv4yMewnrtAC8PFEK/bOPeYcKN50bol22QYaZu
LfpkHfNiFTnfMh8sl/ablPyNY7DUNiP5DRcMdIwmfGQxR5WEQoHL3yPJ42LkB5zs
6jIm26DGNXfwura/mi105+ENH1CaROtRYwkiHb08U6qLXXJz80mWJkT90nr8Asj3
5xN2cUppg74nG3YVav/38P48T56hG1NHbYF5uOCske19F6wi9maUoto/3vEr0rnX
JUp2KODmKdvBI7co245lHBABWikk8VfejQSlCtDBXn644ZMtAdoxKNfR2WTFVEwJ
iyd1Fzx0yujuiXDROLhISLQDRjVVAvawrAtLZWYK31bY7KlezPlQnl/D9Asxe85l
8jO5+0LdJ6VyOs/Hd4w52alDW/MFySDZSfQHMTIc30hLBJ8OnCEIvluVQQ2UQvoW
+no177N9L2Y+M9TcTA62ZyMXShHQGeh20rb4kK8f+iFX8NxtdHVSkxMEFSfDDyQ=
-----END CERTIFICATE-----
"""

COUNTRY_NAMES = {
    "AD": "Andorra", "AE": "United Arab Emirates", "AL": "Albania", "AM": "Armenia",
    "AR": "Argentina", "AT": "Austria", "AU": "Australia", "AZ": "Azerbaijan",
    "BA": "Bosnia and Herzegovina", "BD": "Bangladesh", "BE": "Belgium", "BG": "Bulgaria",
    "BM": "Bermuda", "BN": "Brunei", "BO": "Bolivia", "BR": "Brazil",
    "BS": "Bahamas", "BT": "Bhutan", "BY": "Belarus", "CA": "Canada",
    "CH": "Switzerland", "CL": "Chile", "CN": "China", "CO": "Colombia",
    "CR": "Costa Rica", "CU": "Cuba", "CY": "Cyprus", "CZ": "Czech Republic",
    "DE": "Germany", "DK": "Denmark", "DO": "Dominican Republic", "DZ": "Algeria",
    "EC": "Ecuador", "EE": "Estonia", "EG": "Egypt", "ES": "Spain",
    "FI": "Finland", "FR": "France", "GB": "United Kingdom", "GE": "Georgia",
    "GH": "Ghana", "GL": "Greenland", "GR": "Greece", "GT": "Guatemala",
    "GU": "Guam", "HK": "Hong Kong", "HN": "Honduras", "HR": "Croatia",
    "HU": "Hungary", "ID": "Indonesia", "IE": "Ireland", "IL": "Israel",
    "IM": "Isle of Man", "IN": "India", "IS": "Iceland", "IT": "Italy",
    "JE": "Jersey", "JM": "Jamaica", "JP": "Japan", "KE": "Kenya",
    "KH": "Cambodia", "KR": "South Korea", "KY": "Cayman Islands", "KZ": "Kazakhstan",
    "LA": "Laos", "LB": "Lebanon", "LI": "Liechtenstein", "LK": "Sri Lanka",
    "LT": "Lithuania", "LU": "Luxembourg", "LV": "Latvia", "MA": "Morocco",
    "MC": "Monaco", "MD": "Moldova", "ME": "Montenegro", "MK": "North Macedonia",
    "MM": "Myanmar", "MN": "Mongolia", "MO": "Macao", "MT": "Malta",
    "MX": "Mexico", "MY": "Malaysia", "NG": "Nigeria", "NL": "Netherlands",
    "NO": "Norway", "NP": "Nepal", "NZ": "New Zealand", "PA": "Panama",
    "PE": "Peru", "PH": "Philippines", "PK": "Pakistan", "PL": "Poland",
    "PR": "Puerto Rico", "PT": "Portugal", "QA": "Qatar", "RO": "Romania",
    "RS": "Serbia", "SA": "Saudi Arabia", "SE": "Sweden", "SG": "Singapore",
    "SI": "Slovenia", "SK": "Slovakia", "TH": "Thailand", "TR": "Turkey",
    "TT": "Trinidad and Tobago", "TW": "Taiwan", "UA": "Ukraine", "US": "United States",
    "UY": "Uruguay", "UZ": "Uzbekistan", "VE": "Venezuela", "VN": "Vietnam",
    "ZA": "South Africa",
}

_P = (1 << 255) - 19
_A24 = 121665
_BASEPOINT = (9).to_bytes(32, "little")


class PIAAuthError(RuntimeError):
    """Raised when PIA credentials or auth token are rejected/expired."""


def protect_secret(secret):
    """Protect a secret with the current Windows user DPAPI."""
    if not secret or os.name != "nt":
        return ""

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32),
                    ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    raw = str(secret).encode("utf-8")
    source = ctypes.create_string_buffer(raw)
    input_blob = DataBlob(len(raw), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    output_blob = DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not crypt32.CryptProtectData(
        ctypes.byref(input_blob), "SurfProxyManager", None, None, None, 0,
        ctypes.byref(output_blob)
    ):
        raise OSError("Windows DPAPI không thể mã hóa secret")
    try:
        encrypted = ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(output_blob.pbData)
    return "dpapi:" + base64.urlsafe_b64encode(encrypted).decode("ascii")


def unprotect_secret(blob):
    """Unprotect a Windows DPAPI blob created by protect_secret."""
    if not blob:
        return ""
    if os.name != "nt" or not str(blob).startswith("dpapi:"):
        return ""

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32),
                    ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    encrypted = base64.urlsafe_b64decode(str(blob)[6:].encode("ascii"))
    source = ctypes.create_string_buffer(encrypted)
    input_blob = DataBlob(len(encrypted), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    output_blob = DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not crypt32.CryptUnprotectData(
        ctypes.byref(input_blob), None, None, None, None, 0,
        ctypes.byref(output_blob)
    ):
        return ""
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData).decode("utf-8")
    finally:
        kernel32.LocalFree(output_blob.pbData)


def _cswap(swap, x_2, x_3):
    dummy = swap * (x_2 ^ x_3)
    return x_2 ^ dummy, x_3 ^ dummy


def x25519(scalar_bytes, u_bytes):
    """RFC 7748 X25519 scalar multiplication using Python standard library only."""
    k = bytearray(scalar_bytes)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    scalar = int.from_bytes(k, "little")

    u_arr = bytearray(u_bytes)
    u_arr[31] &= 127
    u = int.from_bytes(u_arr, "little") % _P

    x_1 = u
    x_2, z_2 = 1, 0
    x_3, z_3 = u, 1
    swap = 0
    for t in range(254, -1, -1):
        k_t = (scalar >> t) & 1
        swap ^= k_t
        x_2, x_3 = _cswap(swap, x_2, x_3)
        z_2, z_3 = _cswap(swap, z_2, z_3)
        swap = k_t

        a = (x_2 + z_2) % _P
        aa = (a * a) % _P
        b = (x_2 - z_2) % _P
        bb = (b * b) % _P
        e = (aa - bb) % _P
        c = (x_3 + z_3) % _P
        d = (x_3 - z_3) % _P
        da = (d * a) % _P
        cb = (c * b) % _P
        x_3 = pow(da + cb, 2, _P)
        z_3 = (x_1 * pow(da - cb, 2, _P)) % _P
        x_2 = (aa * bb) % _P
        z_2 = (e * (aa + _A24 * e)) % _P

    x_2, x_3 = _cswap(swap, x_2, x_3)
    z_2, z_3 = _cswap(swap, z_2, z_3)
    res = (x_2 * pow(z_2, _P - 2, _P)) % _P
    return res.to_bytes(32, "little")


def generate_wireguard_keypair():
    """Return a clamped Curve25519 (private_key_b64, public_key_b64) pair for WireGuard."""
    priv = bytearray(secrets.token_bytes(32))
    priv[0] &= 248
    priv[31] &= 127
    priv[31] |= 64
    priv_bytes = bytes(priv)
    pub_bytes = x25519(priv_bytes, _BASEPOINT)
    return (
        base64.b64encode(priv_bytes).decode("ascii"),
        base64.b64encode(pub_bytes).decode("ascii"),
    )


def normalize_regions(payload):
    """Extract online WireGuard server entries from PIA serverlist v6 payload."""
    if not isinstance(payload, dict):
        raise RuntimeError("PIA VPN trả về danh sách server không hợp lệ")
    wg_port = DEFAULT_WG_PORT
    wg_groups = (payload.get("groups") or {}).get("wg") or []
    if wg_groups and isinstance(wg_groups[0], dict):
        ports = wg_groups[0].get("ports") or []
        if ports:
            wg_port = int(ports[0])

    result = []
    for region in payload.get("regions", []):
        if not isinstance(region, dict) or region.get("offline"):
            continue
        region_id = str(region.get("id") or "").strip()
        region_name = str(region.get("name") or region_id).strip()
        cc = str(region.get("country") or "").strip().upper()
        dns = str(region.get("dns") or "").strip()
        geo = bool(region.get("geo"))
        pf = bool(region.get("port_forward"))
        wg_list = (region.get("servers") or {}).get("wg") or []
        valid_wg = [
            w for w in wg_list
            if isinstance(w, dict) and str(w.get("ip") or "").strip() and str(w.get("cn") or "").strip()
        ]
        if not region_id or not valid_wg:
            continue
        multi = len(valid_wg) > 1
        for wg in valid_wg:
            ip = str(wg["ip"]).strip()
            cn = str(wg["cn"]).strip()
            result.append({
                "id": f"{region_id}:{ip}",
                "region_id": region_id,
                "region_name": region_name,
                "name": f"{region_name} ({cn})" if multi else region_name,
                "country_code": cc,
                "country": COUNTRY_NAMES.get(cc, cc or region_name),
                "dns": dns,
                "ip": ip,
                "cn": cn,
                "port": wg_port,
                "endpoint": f"{ip}:{wg_port}",
                "geo": geo,
                "port_forward": pf,
                "status": "online",
            })
    result.sort(key=lambda item: (item["country"], item["region_name"], item["cn"], item["ip"]))
    return result


def config_filename(server):
    """Return a stable, filesystem-safe config filename for a PIA catalog server."""
    region = re.sub(r"[^\w-]+", "_", str(server.get("region_id") or "region"), flags=re.UNICODE).strip("_")
    ip_slug = re.sub(r"[^\w]+", "_", str(server.get("ip") or "server")).strip("_")
    base = f"pia-{region[:40]}-{ip_slug[:40]}"
    return f"{base}.conf"


def build_wireguard_config(reg, private_key, keepalive=25):
    """Build a PIA WireGuard client config consumable by wireproxy."""
    if not private_key or not str(private_key).strip():
        raise ValueError("Thiếu private key WireGuard cho PIA VPN")
    server_key = str(reg.get("server_key") or "").strip()
    server_ip = str(reg.get("server_ip") or "").strip()
    server_port = int(reg.get("server_port") or DEFAULT_WG_PORT)
    peer_ip = str(reg.get("peer_ip") or "").strip()
    if not server_key or not server_ip or not peer_ip:
        raise ValueError("Phản hồi addKey của PIA VPN thiếu server_key, server_ip hoặc peer_ip")
    if "/" not in peer_ip:
        peer_ip = f"{peer_ip}/32"
    dns_list = [str(d).strip() for d in (reg.get("dns_servers") or []) if str(d).strip()] or list(DEFAULT_DNS)
    keepalive_line = f"PersistentKeepalive = {int(keepalive)}\n" if keepalive else ""
    return (
        "[Interface]\n"
        f"Address = {peer_ip}\n"
        f"PrivateKey = {str(private_key).strip()}\n"
        f"DNS = {', '.join(dns_list)}\n\n"
        "[Peer]\n"
        f"PublicKey = {server_key}\n"
        "AllowedIPs = 0.0.0.0/0\n"
        f"Endpoint = {server_ip}:{server_port}\n"
        f"{keepalive_line}"
    )


class _PIAHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection that connects directly to server IP while validating SNI against CN."""

    def __init__(self, ip, port, cn, context, timeout=15):
        super().__init__(cn, port, timeout=timeout, context=context)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _pia_ssl_context():
    ctx = ssl.create_default_context(cadata=PIA_CA_CERT)
    # PIA's official 2014 CA cert does not mark Basic Constraints critical;
    # Python 3.13+ enables VERIFY_X509_STRICT by default which rejects it.
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


def _default_add_key(ip, port, cn, token, pubkey, timeout=15):
    ctx = _pia_ssl_context()
    conn = _PIAHTTPSConnection(ip, int(port), cn, ctx, timeout=timeout)
    try:
        query = urllib.parse.urlencode({"pt": token, "pubkey": pubkey})
        conn.request("GET", f"/addKey?{query}", headers={"User-Agent": "SurfProxyManager"})
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", "replace")
        return resp.status, body
    finally:
        conn.close()


class PIAVPNClient:
    def __init__(self, opener=None, add_key_fn=None):
        self.opener = opener or urllib.request.urlopen
        self.add_key_fn = add_key_fn or _default_add_key

    def fetch_token(self, username, password):
        user = str(username or "").strip()
        pw = str(password or "").strip()
        if not user or not pw:
            raise ValueError("Nhập đầy đủ tài khoản và mật khẩu PIA VPN")
        data = urllib.parse.urlencode({"username": user, "password": pw}).encode("utf-8")
        req = urllib.request.Request(
            TOKEN_URL,
            data=data,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "SurfProxyManager",
            },
        )
        try:
            with self.opener(req, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "replace")
            except Exception:
                pass
            if exc.code in (400, 401, 403):
                raise PIAAuthError("Tài khoản hoặc mật khẩu PIA VPN không đúng") from None
            if exc.code == 429:
                raise RuntimeError("PIA VPN đang giới hạn tần suất đăng nhập, hãy thử lại sau ít phút") from None
            raise RuntimeError(f"PIA VPN lỗi đăng nhập HTTP {exc.code}: {body[:160]}") from None
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Không kết nối được máy chủ đăng nhập PIA VPN: {exc}") from None

        token = str(payload.get("token") or "").strip() if isinstance(payload, dict) else ""
        if not token:
            raise PIAAuthError("PIA VPN không trả về token đăng nhập")
        return token

    def fetch_catalog(self):
        req = urllib.request.Request(
            SERVERLIST_URL,
            headers={"Accept": "application/json", "User-Agent": "SurfProxyManager"},
        )
        try:
            with self.opener(req, timeout=30) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"PIA VPN lỗi tải catalog HTTP {exc.code}") from None
        except OSError as exc:
            raise RuntimeError(f"Không tải được danh sách server PIA VPN: {exc}") from None

        first_line = raw.splitlines()[0] if raw else ""
        try:
            payload = json.loads(first_line)
        except ValueError as exc:
            raise RuntimeError(f"Dữ liệu catalog PIA VPN không hợp lệ: {exc}") from None
        return normalize_regions(payload)

    def register_wireguard(self, server, token, keypair=None, timeout=15):
        ip = str(server.get("ip") or "").strip()
        cn = str(server.get("cn") or "").strip()
        port = int(server.get("port") or DEFAULT_WG_PORT)
        if not ip or not cn:
            raise ValueError("Server PIA VPN thiếu IP hoặc CN")
        if not token:
            raise PIAAuthError("Thiếu token PIA VPN")
        priv_b64, pub_b64 = keypair or generate_wireguard_keypair()
        try:
            status, body = self.add_key_fn(ip, port, cn, token, pub_b64, timeout=timeout)
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            raise RuntimeError(f"Không đăng ký được khóa WireGuard với {ip}: {exc}") from None

        try:
            payload = json.loads(body) if body else {}
        except ValueError:
            payload = {}

        msg = str(payload.get("message") or body[:160] or "").strip()
        if status in (401, 403):
            raise PIAAuthError(f"Token PIA VPN hết hạn hoặc bị từ chối: {msg}")
        if status >= 400:
            if "token" in msg.lower() or "login" in msg.lower() or "auth" in msg.lower():
                raise PIAAuthError(f"Token PIA VPN hết hạn: {msg}")
            raise RuntimeError(f"PIA addKey lỗi HTTP {status}: {msg}")
        if not isinstance(payload, dict) or payload.get("status") != "OK":
            if "token" in msg.lower() or "login" in msg.lower() or "auth" in msg.lower():
                raise PIAAuthError(f"Token PIA VPN không hợp lệ: {msg}")
            raise RuntimeError(f"PIA addKey từ chối: {msg or 'không rõ nguyên nhân'}")
        return payload, priv_b64
