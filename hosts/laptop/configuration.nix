{ pkgs, username, ... }:

{
  imports = [
    ./hardware-configuration.nix
    ./media.nix
    ./secrets
    ../../system/tailscale.nix
  ];

  # ASUS Vivobook M5402RA, dual boot with Windows on a separate ESP.
  boot.loader = {
    timeout = 8;
    efi.canTouchEfiVariables = true;
    grub = {
      enable = true;
      device = "nodev";
      efiSupport = true;
      # Keep kernels on the NixOS ESP so GRUB need not unlock LUKS.
      copyKernels = true;
      configurationLimit = 10;
      # Chainload the original Microsoft loader without mounting the Windows ESP.
      extraEntries = ''
        menuentry "Windows Boot Manager" --class windows {
          insmod part_gpt
          insmod fat
          insmod chain
          search --no-floppy --fs-uuid --set=root CC56-5F9E
          chainloader /EFI/Microsoft/Boot/bootmgfw.efi
        }
      '';
    };
  };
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

  networking.hostName = "laptop";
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
      ExecStart = "${pkgs.python3}/bin/python3 -I -u ${../../scripts/tailscale_exit_failover.py}";
      Restart = "always";
      RestartSec = "5s";
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = true;
      PrivateTmp = true;
    };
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
      "https://fymen.cachix.org?priority=60"
    ];
    trusted-public-keys = [
      "fymen.cachix.org-1:9wkRG9Fo1/Nohq48Duqa+NnJjuKsjAvgNhTX+/PsVnY="
    ];
    experimental-features = [ "nix-command" "flakes" ];
    trusted-users = [ "root" ];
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
