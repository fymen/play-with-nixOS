# RackNerd Xray relay

`23.238.90.9` uses BIOS/GRUB, the existing ext4 root partition and swap.
The host imports no desktop or Home Manager modules. Build on the desktop.

```sh
make eval HOST=racknerd-vps
make build HOST=racknerd-vps
make plan HOST=racknerd-vps
make test_deploy HOST=racknerd-vps
make deploy HOST=racknerd-vps
```

With `HOST=racknerd-vps`, the default destination is `root@racknerd-vps`.
The desktop connects directly over IPv6 using the existing trusted IPv4
host key. If IPv6 is unavailable, use `ssh racknerd-vps-via-104` or set
`DEPLOY_HOST=root@racknerd-vps-via-104` to jump through `104-vps-oscar`
over Tailscale. The laptop connects directly over IPv4.
SSH uses the owner's existing Ed25519 key. The migration preserves the host
keys. Password SSH is disabled.

## Tsubasa

The independent `tsubasa.service` listens on IPv4 UDP 15300–15303.
The desktop peer has streams access only (`ips = "none"`). The upstream
server still creates `tsub0` on 10.93.0.1/24. It does not enable gateway
mode, IP forwarding or NAT. The service has a 65% CPU quota and 320 MiB
memory limit on this single-core guest. Xray statistics do not include it.

Desktop runs `yamabiko.service` without a TUN device. Test a single command
without changing the desktop proxy:

```sh
curl --noproxy '' --proxy socks5h://127.0.0.1:10808 https://example.com/
```

The loopback listener is available to local processes. Honk directs only
Yamabiko UDP to the four RackNerd ports straight out, avoiding a second
relay. Apply rule changes in Doona and run `honk-rules diff` before
exporting the snapshot. Verify the source of new sessions on RackNerd.

Both machines use the same agenix ciphertext (`secrets/tsubasa.age`),
a separate 64-character lowercase hex password. Rotate both ends together.
Keep the server and client release pins in `packages/tsubasa.nix` in sync.
Both upstream programs use the PolyForm Noncommercial 1.0.0 license.

## Relay

Clients connect to Cloudflare on port 443 using VLESS, WebSocket and TLS.
The currently selected client address is `172.67.150.190`. Both TLS SNI and
WebSocket Host are `relay.buzhengjingquanlun.com`. The original account and
WebSocket path are preserved from the Ubuntu deployment. Xray listens on loopback
port 10000. The VPS firewall exposes SSH and IPv6 TCP port 443 for this
setup, plus the separate Tsubasa UDP range above.

`xray-template.json` declares the public Xray configuration. `secrets/xray.age`
contains its clients and REALITY credentials. `secrets/tunnel-token.age` authenticates the existing
Cloudflare Tunnel. Agenix decrypts using the preserved SSH host key, and
systemd credentials supply each secret to its DynamicUser service. Re-encrypt
all three secrets (including `aliases.age`) when replacing the host key, using `secrets/secrets.nix`.

The Cloudflare control-plane state is declared in `cloudflare.json`.
Reconcile the existing Tunnel and DNS with an operator-owned API token.
The token needs Tunnel edit and DNS edit/read permissions for this account.

```sh
python3 hosts/racknerd-vps/sync-cloudflare.py \
  --token-file ~/.config/cloudflare/tunnel-api-token
```

The reconciliation command refuses a conflicting DNS record and reuses the
existing Tunnel. Changing a Tunnel ID also requires replacing its encrypted
token. ECH is currently unconfigured.

```sh
ssh root@racknerd-vps systemctl status cf-relay-xray cf-relay-tunnel
ssh root@racknerd-vps journalctl -u cf-relay-tunnel -n 30
```

Cloudflare account credentials and client import files stay outside Git.
Client IP selection is local to the client, so editing it requires no server
rebuild. Import files and QR codes contain authentication information.

### Direct IPv6 REALITY relay

Xray also accepts VLESS with XTLS Vision and REALITY only on `[2607:9d00:2000:307::45ce:7c0c]:443`.
Use `www.haskell.org` as the client SNI and the existing RackNerd client UUID
with the RackNerd REALITY public key and short ID.

The direct IPv6 listener belongs exclusively to Xray. WebSocket is available
only through Cloudflare Tunnel. The existing DNS-only AAAA record is optional
and is not needed by the exported REALITY profiles.

### Client identities and private exports

Use the [shared user management commands](../../docs/relay-users.org) for
local changes and private exports. Run `make user-list HOST=racknerd-vps`
to inspect the checkout. Each client has a random UUID in `xray.age`.
Use a permanent `email` label such as `client-4` on that entry. Both
transports share the label. Never recycle a label or change it during a
UUID rotation. The monitor keeps history by label across reorderings.
Map labels to display names in the encrypted `aliases.age` JSON object.
The dashboard service receives only this alias file. Removing an alias
does not revoke a credential. Remove the corresponding Xray client to
revoke access and deploy the change during a restart window.

The original export command remains available. Run
the export locally with age, OpenSSL, Python 3 and qrencode on PATH.
Choose a new directory outside the checkout.

```sh
python3 -I hosts/racknerd-vps/share.py ~/.local/share/racknerd/export-new
```

Each label gets a private directory with two VLESS links in `links.txt`
and one PNG per transport. Send only the intended user's files. Check
the Cloudflare edge address in `scripts/relay_users.py` if it changes. REALITY uses the IPv6 address
from `cloudflare.json` and the port from `xray-template.json`.
The optional `--identity` selects a different owner identity file.

## Read-only relay dashboard

Open [RackNerd monitoring](http://127.0.0.1:9091/) on desktop. The user unit
uses direct IPv6 SSH and retries when connectivity returns. Both the dashboard
(9091) and Xray StatsService (62789) bind to loopback. Local users can
access the dashboard without a separate password. Keep both ports private.

Check or reconnect the desktop tunnel without restarting Xray.

```sh
systemctl --user status racknerd-monitor-tunnel.service
systemctl --user restart racknerd-monitor-tunnel.service
```

On RackNerd, `racknerd-monitor.service` samples every 10 seconds and keeps
35 days of traffic history in `/var/lib/racknerd-monitor/history.sqlite`.
Totals start at the first sample and use Beijing time. They measure Xray
traffic and may differ from provider billing. Monthly quota alerts are
disabled until `MONTHLY_GIB` is set to a positive value in `monitor.nix`.

An account appears online if Xray lists it or traffic increased in the last
60 seconds. Otherwise it appears idle for up to five minutes after the last
traffic increase, then offline. Shared credentials count as one account.

## In-place migration notes

The original Ubuntu `/etc` is archived on the VPS at
`/etc.ubuntu-before-nixos`. The SSH host keys and console accounts were
preserved. Existing account IDs are retained by NixOS mutable user management.
The encrypted pre-migration configuration backup is held by the operator.

The resolver is declared as a static file for this static-IP server.
Ubuntu integration files were individually archived under
`/root/ubuntu-migration-residue`: `systemd-resolve.conf` (tmpfiles rule that
recreated a broken resolver symlink) and `systemd-update-utmp-runlevel.service`
(an old vendor unit referencing an Ubuntu executable). The old
`systemd-binfmt.service`, `python3.12.conf` and `00rsyslog.conf` were also
archived after their startup failures and permission changes were confirmed.
`/var/log` was restored
to root:root mode 0755 for NixOS log rotation. The temporary SSH port 443 and
its firewall rule were removed after recovering SSH on port 22.
