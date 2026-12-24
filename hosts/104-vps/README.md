# 104 VPS on NixOS

The RakSmart guest switched from Debian to NixOS on 2026-12-23. Native
Xray handles REALITY. The read-only monitor listens on loopback and is
available at http://127.0.0.1:9092 through the desktop SSH tunnel.
3X-UI and Hermes are retired on this host.

Comin tracks `deploy/104-vps` after the initial authorized switch. Check
the selected commit and `/run/current-system` after publication. Avoid
manual switches while Comin is managing the host. See the
[deployment guide](../../docs/deployment.org).

See [shared user management](../../docs/relay-users.org) to list, add,
rotate, revoke or export REALITY accounts. Start with
`make user-list HOST=104-vps`. These commands never deploy.

## Offline checks

Build on desktop. These commands create store outputs without activating a
system or executing the disk plan.

```sh
make build HOST=104-vps
nix build --no-link --no-update-lock-file '.#nixosConfigurations.104-vps.config.system.build.diskoScript'
nix build --no-link --no-update-lock-file '.#checks.x86_64-linux.script-tests'
```

The installation plan targets the 50 GiB virtio disk at `/dev/vda`. It
replaces all partitions with GPT, a 1 GiB FAT EFI partition mounted at
`/boot` and an ext4 root. GRUB uses the removable EFI path. The 4 GiB
swap file is created on the new root. Recheck UEFI, disk identity, both
MAC addresses, MTU 1450 and the default route before scheduling downtime.
The temporary installer must also have working access through the public
NIC. Test its network configuration before allowing any partition changes.

## Recovery material

Keep the owner SSH identity and encrypted backup outside the checkout.
Verify each backup directory with `sha256sum -c SHA256SUMS`. Test decryption
with the owner identity before changing the server. The Debian export
excludes the 3X-UI database, panel credentials and previous statistics.
Use the refreshed archive from the cutover directory together with the
inventory and encrypted service files from the initial backup. Neither
archive covers changes made after the migration.

* `system.tar.zst.age` contains SSH host keys, authorized keys, selected
  system and network files, EFI reference files, root and user home data,
  and Tailscale state. Restore selected files only. Never overwrite NixOS
  account databases, networking, boot files or configuration with Debian files.
* `inventory.txt.age` records disk, network, port and identity information.
* `xray.age` contains the native VLESS/REALITY configuration. The migration
  includes both live clients, including the one missing from the old
  generated JSON. Keep each existing UUID, flow, server name, private key
  and short ID. Keep accounting IDs stable.
* `aliases.age` maps those IDs to the previous client labels. `henry.age`
  holds the local password hash. The repository copies use the current
  Ed25519 host key and owner as recipients. The legacy Cloudflare credential
  is inactive and remains encrypted to its earlier recipients.

## Disaster recovery from the Debian export

1. Verify independent console and rescue access, backup readability and a
   maintenance window. A clean install has no Debian rollback generation.
   The selective backup cannot reproduce the old 3X-UI installation.
2. After explicit authorization, boot the temporary installer and run the
   prepared disko script only after verifying SSH and disk identity.
   Inject the original SSH host keys into the new root
   before activation so agenix can decrypt at first boot. Preserve private
   key modes. Verify fingerprints against the encrypted inventory.
3. Restore only the intended home data with numeric ownership. Keep oscar
   (1002) and henry (1003) unprivileged. SSH uses public keys only. Both
   root keys are retained. Henry initially has only console access.
4. Restore the latest Tailscale state and profile data before starting
   tailscaled, with the previous instance offline. Never run two instances
   with the same identity. Confirm the node IP, ACL restrictions, lack of
   exit-node use and connectivity to the desktop. Reauthorize if required.
5. Check SSH on 22, REALITY on public TCP 443, the loopback Xray StatsService
   on 62789 and the local-only monitor on 9092. Test each client and verify
   independent traffic deltas. Test a normal reboot and the rescue path.
   If boot fails, use the provider rescue system to repair EFI, networking
   or missing keys. Keep the backup until recovery and reboot tests pass.
6. The desktop Home Manager unit `104-vps-monitor-tunnel` forwards local
   9092 via `104-vps-oscar`. Check /api/status through the tunnel. Keep
   the StatsService and monitor bound to loopback.
