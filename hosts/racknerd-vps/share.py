"""Export VLESS profiles locally. Never print a URI or pass it via argv."""
import argparse
import base64
from ipaddress import IPv6Address
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import quote, urlencode
from uuid import UUID

ROOT = Path(__file__).resolve().parent


def decrypt(name, identity):
    return json.loads(subprocess.check_output(
        ["age", "-d", "-i", identity, ROOT / "secrets" / (name + ".age")], timeout=30))


def public_key(secret):
    # OpenSSL takes RFC 8410 PKCS#8 DER on stdin and emits SubjectPublicKeyInfo.
    raw = base64.urlsafe_b64decode(secret + "==")
    if len(raw) != 32:
        raise ValueError("Bad REALITY key length")
    der = bytes.fromhex("302e020100300506032b656e04220420") + raw
    pub = subprocess.check_output(
        ["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"],
        input=der, timeout=5)
    if len(pub) != 44 or not pub.startswith(bytes.fromhex("302a300506032b656e032100")):
        raise ValueError("Unexpected X25519 public key")
    return base64.urlsafe_b64encode(pub[-32:]).decode().rstrip("=")


def profiles(secret):
    relay = json.loads((ROOT / "cloudflare.json").read_text())
    host = relay["hostname"]
    address = IPv6Address(relay["direct_ipv6"]["content"])
    entries = json.loads((ROOT / "xray-template.json").read_text())["inbounds"]
    inbound = {i["tag"]: i["streamSettings"] for i in entries}
    port = next(i["port"] for i in entries if i["tag"] == "reality")
    reality = secret["reality"]
    return {
        "WebSocket": ("172.67.150.190:443", dict(type="ws", security="tls", host=host,
            sni=host, path=inbound["websocket"]["wsSettings"]["path"], alpn="http/1.1")),
        "REALITY": (f"[{address}]:{port}", dict(type="tcp", security="reality", flow="xtls-rprx-vision",
            sni=inbound["reality"]["realitySettings"]["serverNames"][0], fp="chrome",
            pbk=public_key(reality["privateKey"]), sid=reality["shortIds"][0])),
    }


def export(output, secret, names):
    clients = {c["email"]: str(UUID(c["id"])) for c in secret["clients"]}
    if (len(clients) != len(secret["clients"]) or len(set(clients.values())) != len(clients)
            or any(not re.fullmatch(r"client-[1-9][0-9]*", k) or not names.get(k)
                   for k in clients)):
        raise ValueError("Duplicate or invalid client or missing alias")
    endpoints = profiles(secret)
    if output.resolve().is_relative_to(ROOT.parents[1]):
        raise ValueError("Choose a new directory outside the repository")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for key, uid in clients.items():
        folder = output / key
        folder.mkdir(mode=0o700)
        with (folder / "links.txt").open("x", encoding="utf-8") as links:
            for label, (address, opts) in endpoints.items():
                query = urlencode(dict(encryption="none", **opts), quote_via=quote)
                title = quote(f"RackNerd {names[key]} {label}", safe="")
                uri = f"vless://{uid}@{address}?{query}#{title}"
                links.write(uri + "\n")
                subprocess.run(["qrencode", "-s", "7", "-o", folder / (label + ".png")],
                               input=uri.encode(), timeout=10, check=True)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--identity", type=Path, default=Path.home() / ".ssh/id_ed25519")
    args = parser.parse_args()
    export(args.output, decrypt("xray", args.identity), decrypt("aliases", args.identity))
