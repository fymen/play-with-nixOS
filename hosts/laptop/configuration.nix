{ pkgs, username, ... }:

{
  imports = [
    ./hardware-configuration.nix
    ./media.nix
    ./secrets
    ../../system/tailscale.nix
  ];

  # ASUS Vivobook M5402RA, dual boot with Windows on a separate ESP.
  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;
  boot.initrd.luks.devices.cryptroot = {
    device = "/dev/disk/by-partlabel/NIXOS-LUKS";
    allowDiscards = true;
  };
  boot.kernelParams = [ "amd_pstate=active" ];
  hardware.cpu.amd.updateMicrocode = true;
  hardware.graphics.enable = true;
  services.asusd.enable = true;

  services.fstrim.enable = true;
  services.btrfs.autoScrub = {
    enable = true;
    interval = "monthly";
    fileSystems = [ "/" ];
  };

  networking.hostName = "vivobook-nixos";
  networking.networkmanager.enable = true;
  time.timeZone = "Asia/Shanghai";
  time.hardwareClockInLocalTime = true;

  # Keep Tailscale DNS and peer access during direct WAN fallback.
  systemd.services.tailscale-exit-failover = {
    description = "Fall back to local internet when the desktop exit node is unreachable";
    wantedBy = [ "multi-user.target" ];
    wants = [ "tailscaled.service" ];
    after = [ "tailscaled.service" ];
    path = [ pkgs.tailscale ];
    serviceConfig = {
      Restart = "always";
      RestartSec = "5s";
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = true;
      PrivateTmp = true;
    };
    script = ''
      exec ${pkgs.python3}/bin/python3 -u - <<'PYTHON'
      import json
      import subprocess
      import time

      DESKTOP = "100.120.123.64"
      NODE_ID = "nVxSyh24gR11CNTRL"

      def tailscale(*args):
          return subprocess.run(
              ["tailscale", *args], capture_output=True, text=True, timeout=5
          )

      def read_json(*args):
          result = tailscale(*args)
          result.check_returncode()
          return json.loads(result.stdout)

      def probe():
          status = read_json("status", "--json")
          if status.get("BackendState") != "Running":
              return None
          prefs = read_json("debug", "prefs")
          selected = prefs.get("ExitNodeID") or prefs.get("ExitNodeIP")
          if selected and selected not in (NODE_ID, DESKTOP):
              return None
          peer = next((p for p in (status.get("Peer") or {}).values()
                       if p.get("ID") == NODE_ID), {})
          reachable = (
              peer.get("ExitNodeOption")
              and DESKTOP in peer.get("TailscaleIPs", [])
              and tailscale("ping", "--tsmp", "--c=1", "--timeout=3s", DESKTOP).returncode == 0
          )
          if selected and not reachable:
              return "direct"
          if not selected and reachable:
              return "desktop"
          return None

      def main():
          pending = None
          while True:
              start = time.monotonic()
              try:
                  action = probe()
                  now = time.monotonic()
                  if action != pending:
                      pending = action
                      since = now
                      if action:
                          print("Waiting to switch to", action)
                  if action and now - since >= (60 if action == "direct" else 30):
                      if action == "direct":
                          args = ["--exit-node=", "--exit-node-allow-lan-access=false"]
                      else:
                          args = ["--exit-node=" + DESKTOP, "--exit-node-allow-lan-access=true"]
                      tailscale("set", *args).check_returncode()
                      print("Switched to", action)
                      pending = None
              except (subprocess.SubprocessError, ValueError, OSError) as exc:
                  # A local daemon error is not evidence that desktop is down.
                  pending = None
                  print("Tailscale check or switch failed:", type(exc).__name__)
              time.sleep(max(1, 5 - (time.monotonic() - start)))

      if __name__ == "__main__":
          main()
      PYTHON
    '';
  };

  services.openssh = {
    enable = true;
    openFirewall = true;
    settings = {
      PubkeyAuthentication = true;
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
      X11Forwarding = false;
    };
  };

  users.users.${username} = {
    isNormalUser = true;
    uid = 1001;
    extraGroups = [ "wheel" ];
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBjK6DOt7/zGUdDUpKTf1oB37+nZp8fiIBYcGAeDxS5y oscar@laptop"
    ];
  };
  security.sudo.wheelNeedsPassword = true;

  nix.settings = {
    substituters = [
      "https://mirrors.tuna.tsinghua.edu.cn/nix-channels/store"
      "https://cache.nixos.org"
    ];
    experimental-features = [ "nix-command" "flakes" ];
    trusted-users = [ "root" "@wheel" ];
  };

  services.displayManager.sddm.enable = true;
  services.desktopManager.plasma6.enable = true;
  fonts.packages = with pkgs; [
    noto-fonts
    noto-fonts-cjk-sans
    noto-fonts-color-emoji
  ];
  environment.systemPackages = with pkgs; [
    git
    vim
    wget
    curl
    htop
    btop
    pciutils
    usbutils
    firefox
    sbctl
  ];

  system.stateVersion = "26.11";
}
