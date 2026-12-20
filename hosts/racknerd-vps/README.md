# RackNerd Cloudflare relay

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
The desktop uses `104-vps-oscar` over Tailscale as its SSH jump host. That peer
must be online even when the Hermes tunnel is stopped. The laptop connects
directly. On another machine, configure the SSH alias or set
`DEPLOY_HOST=root@23.238.90.9`.
SSH uses the owner's existing Ed25519 key. The migration preserves the host
keys. Password SSH is disabled.

## Relay

Clients connect to Cloudflare on port 443 using VLESS, WebSocket and TLS.
The currently selected client address is `172.67.150.190`. Both TLS SNI and
WebSocket Host are `relay.buzhengjingquanlun.com`. The UUID and WebSocket
path are preserved from the Ubuntu deployment. Xray listens on loopback
port 10000. The VPS firewall exposes SSH and TCP port 443.

`xray-template.json` declares the public Xray configuration. `secrets/xray.age`
contains its clients and REALITY credentials. `secrets/tunnel-token.age` authenticates the existing
Cloudflare Tunnel. Agenix decrypts using the preserved SSH host key, and
systemd credentials supply each secret to its DynamicUser service. Re-encrypt
both secrets when replacing the host key, using `secrets/secrets.nix`.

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

### Direct IPv4 REALITY relay

Xray also accepts VLESS with XTLS Vision and REALITY on `23.238.90.9:443`.
Use `www.haskell.org` as the client SNI and the existing RackNerd client UUID
with the RackNerd REALITY public key and short ID.

### Direct IPv6 relay

`relay6.buzhengjingquanlun.com` has a DNS-only AAAA record. Caddy binds to the
public IPv6 address on TCP port 443, obtains its certificate with TLS-ALPN-01,
and forwards the existing WebSocket path to Xray on loopback. A separate VLESS
profile can use the new hostname as its address, TLS SNI, and WebSocket Host
with the existing client credentials and path.

Reconcile just the direct hostname with the same API token:

```sh
python3 hosts/racknerd-vps/sync-cloudflare.py --direct-ipv6 \
  --token-file ~/.config/cloudflare/tunnel-api-token
```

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
