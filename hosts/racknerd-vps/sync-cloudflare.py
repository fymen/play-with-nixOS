#!/usr/bin/env python3
"""Reconcile this host's existing Tunnel and DNS using a local API token."""
import argparse
import ipaddress
import json
from pathlib import Path
from urllib.request import Request, urlopen

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--token-file", type=Path, required=True)
parser.add_argument("--config", type=Path, default=Path(__file__).with_name("cloudflare.json"))
parser.add_argument("--direct-ipv6", action="store_true",
                    help="reconcile only the direct IPv6 relay DNS record")
args = parser.parse_args()
settings = json.loads(args.config.read_text())
token = args.token_file.expanduser().read_text().strip()


def api(path, method="GET", body=None):
    request = Request(
        "https://api.cloudflare.com/client/v4/" + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method=method,
    )
    with urlopen(request, timeout=30) as response:
        data = json.load(response)
    if not data.get("success"):
        raise RuntimeError(data.get("errors"))
    return data["result"]


dns = f"zones/{settings['zone_id']}/dns_records"
if args.direct_ipv6:
    record = settings["direct_ipv6"]
    records = api(dns + "?name=" + record["name"])
    if not records:
        api(dns, "POST", record)
    elif (len(records) != 1 or records[0]["type"] != "AAAA"
          or ipaddress.IPv6Address(records[0]["content"]) != ipaddress.IPv6Address(record["content"])
          or records[0].get("proxied") is not False):
        raise RuntimeError("Direct relay DNS name conflicts with the desired DNS-only AAAA record")
    print("Direct IPv6 DNS record matches", record["name"])
    raise SystemExit(0)

tunnel = f"accounts/{settings['account_id']}/cfd_tunnel/{settings['tunnel_id']}"
# Check for a DNS collision before making either change.
records = api(dns + "?name=" + settings["hostname"])
target = settings["tunnel_id"] + ".cfargotunnel.com"
if records and (len(records) != 1 or records[0]["type"] != "CNAME"
                or records[0]["content"].rstrip(".") != target):
    raise RuntimeError("DNS name belongs to another service; inspect before changing")
current = api(tunnel + "/configurations")
if current.get("config", {}).get("ingress") != settings["config"]["ingress"]:
    api(tunnel + "/configurations", "PUT", {"config": settings["config"]})
record = {"type": "CNAME", "name": settings["hostname"], "content": target,
          "proxied": True, "ttl": 1}
if not records:
    api(dns, "POST", record)
elif not records[0].get("proxied"):
    api(dns + "/" + records[0]["id"], "PATCH", {"proxied": True})
print("Cloudflare configuration matches", settings["hostname"])
