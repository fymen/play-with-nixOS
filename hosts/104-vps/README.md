# 104-vps

The `104-vps` flake target manages the x86-64 KVM instance at
`104.233.232.14`. It uses UEFI/GRUB, the existing ext4 root and EFI system
partitions, and the existing swap file. Recheck the filesystem UUIDs and both
NIC MAC addresses after provider reprovisioning. The public and private
interfaces have static addresses and a 1450-byte MTU.

The host serves Xray VLESS/REALITY on TCP 443 and VLESS/WebSocket on
`127.0.0.1:10000` for the existing Cloudflare Tunnel. Agenix decrypts the
original Xray JSON configuration and Tunnel token using the preserved host
key. Systemd supplies the decrypted files to the services through
`LoadCredential`. Keep operator and client import files outside Git. The
provider's QEMU guest agent is enabled.

## Deployment

The VPS cache workflow builds all four VPS systems on `master` and uploads
their closures to `fymen.cachix.org` using the repository's
`CACHIX_AUTH_TOKEN`. After all cache jobs succeed, it advances the deployment
branches for RakSmart, RackNerd, and Oracle to the cached commit. Comin on
RakSmart polls `deploy/104-vps` every minute and switches to its `104-vps`
configuration.

Once the first workflow run has published the deployment branch, bootstrap
Comin with `make deploy HOST=104-vps` from the same revision and check
`systemctl status comin` and `journalctl -u comin` on the VPS. The SSH targets
also provide a manual recovery path. Stop `comin.service` before manually
switching to a recovery configuration while troubleshooting.

Run the SSH deployment targets from the repository root with the existing
flake lock.

```sh
make eval HOST=104-vps
make build HOST=104-vps
make test_deploy HOST=104-vps
make deploy HOST=104-vps
```

The default target uses the `root@104-vps` SSH alias. On machines without
that alias, set `DEPLOY_HOST=root@104.233.232.14`. Verify the ED25519 host key before
any deployment. Its fingerprint at migration was
`SHA256:orbqIEqtM5qgFXJ3UJOlgryuMkWkIU/e3ywkyHZjWvo`.
If the host key changes, verify the new key independently and re-encrypt
the files for the new agenix recipient.

Check the two relay units, Xray listeners, and Tunnel readiness after deployment:

```sh
systemctl --failed --type=service
systemctl is-active sshd new-vps-xray new-vps-cloudflared
ss -lnt '( sport = :443 or sport = :10000 )'
curl -fsS http://127.0.0.1:19191/ready
```

The first boot from Ubuntu requires its own migration step. The migration uses
a provider snapshot for recovery, archives the old root at `/old-root`, and
preserves the original SSH host keys. Keep the snapshot until the permanent
NixOS boot and application checks pass.
