# Edit this configuration file to define what should be installed on
# your system.  Help is available in the configuration.nix(5) man page
# and in the NixOS manual (accessible by running ‘nixos-help’).
{
  config,
  pkgs,
  inputs,
  lib,
  username,
  ...
}:
let
  # Keep project and model paths stable, including absolute links in Strata packs.
  dataBind = path: {
    device = "/data/${path}";
    fsType = "none";
    options = [
      "bind"
      "nofail"
      "x-systemd.requires-mounts-for=/data"
      "x-systemd.before=local-fs.target"
    ];
  };
  motionDir = "projects/anime/martial-motion";
  strataDir = "/home/${username}/.local/share/strata-qwen4";
  inherit (import ./variables.nix)
    wallpaper
  ;
in
{
  imports =
    [ # Include the results of the hardware scan.
      ./hardware-configuration.nix
      ../../config/themes
      ./honk.nix
      ./yamabiko.nix
      ../../system/system.nix
      ../../system/system-packages.nix
      ../../system/desktop-packages.nix
      ../../system/desktop-base.nix
      ../../system/agent-identities.nix
      inputs.codex-desktop-linux.nixosModules.default
      # ../../system/window-systems
      ../../system/fonts.nix
      ../../system/tailscale.nix
      # ../../system/virtualisation.nix
      ../../modules/amd-drivers.nix
      ../../modules/intel-drivers.nix
      ../../modules/nvidia-drivers.nix
      ../../modules/nvidia-prime-drivers.nix

      ./secrets
    ];

  fileSystems."/data" = {
    device = "/dev/disk/by-uuid/23a0e80c-fdc2-4b44-b8c7-5a55537b9abf";
    fsType = "ext4";
    options = [ "nofail" "x-systemd.device-timeout=10s" "nodev" "nosuid" ];
  };

  fileSystems."/home/${username}/${motionDir}/generated" = dataBind "${motionDir}/generated";
  fileSystems."/home/${username}/${motionDir}/archive" = dataBind "${motionDir}/archive";
  fileSystems."${strataDir}/models" = dataBind "models/strata-qwen4/models";
  fileSystems."${strataDir}/packs" = dataBind "models/strata-qwen4/packs";

  boot.loader = {
    timeout = 3;

    grub = {
      enable = true;
      efiSupport = true;
      efiInstallAsRemovable = true; # Otherwise /boot/EFI/BOOT/BOOTX64.EFI isn't generated
      devices = ["nodev"];
      useOSProber = true;
      default = "saved";
    };
  };
  # Load the CMOS clock before stage 2 applies the Windows-compatible LOCAL
  # offset. A late rtc0 probe otherwise resets the system clock as if RTC were UTC.
  boot.initrd.kernelModules = [ "rtc_cmos" ];

  networking.hostName = "desktop"; # Define your hostname.

  nix.settings = {
    substituters = [ "https://cache.nixos-cuda.org" ];
    trusted-public-keys = [
      "cache.nixos-cuda.org:74DUi4Ye579gUqzH4ziL9IyiJBlDpMRn9MBN8oNan9M="
    ];
  };

  nixpkgs.overlays = [
    inputs.emacs-overlay.overlay
    (import ../../packages/codex-overlay.nix)
    (final: prev: {
      # Mainline b12662 supports both MiniCPM-V 4.7 and Inkling's mainline GGUF.
      llama-cpp-minicpm = (prev.llama-cpp.override {
        cudaSupport = true;
        # Keep the pinned llama.cpp and NVML on the same CUDA toolchain.
        cudaPackages = prev.cudaPackages_12;
      }).overrideAttrs (old: {
        version = "12662";
        src = prev.fetchFromGitHub {
          owner = "ggml-org";
          repo = "llama.cpp";
          rev = "b12662";
          hash = "sha256-mYD05rUpGnSJTO1r4YAop0TjaPAqo0CuTXG3vejWF78=";
        };
        # The web UI is disabled, so neither npm nor Node.js is needed.
        nativeBuildInputs = builtins.filter
          (input: !(builtins.elem (lib.getName input) ["npm-config-hook" "nodejs"]))
          old.nativeBuildInputs;
        buildInputs = old.buildInputs ++ [ prev.cudaPackages_12.cuda_nvml_dev ];
        npmDeps = null;
        preConfigure = "";
        cmakeFlags = old.cmakeFlags ++ [
          "-DLLAMA_BUILD_WEBUI=OFF"
          "-DLLAMA_BUILD_UI=OFF"
          "-DLLAMA_BUILD_COMMIT:STRING=1f3ea67"
          "-DCMAKE_CUDA_ARCHITECTURES=89"
        ];
      });
    })
  ];
  services.llama-cpp = {
    # Strata serves Qwen4 on port 8095. Keep the router settings for rollback.
    enable = false;
    package = pkgs.llama-cpp-minicpm;
    settings = {
      host = "127.0.0.1";
      port = 8080;
      models-max = 1;
      models-preset = pkgs.writeText "local-models.ini" ''
        version = 1
        [*]
        ctx-size = 65536
        parallel = 1
        flash-attn = on
        cache-type-k = q4_0
        cache-type-v = q4_0
        fit = on
        fit-target = 1536
        jinja = true
        [minicpm-v-4.7-35b-a3b]
        model = /home/minicpm-models/MiniCPM-V-4_7-35B-A3B-Q4_K_M.gguf
        mmproj = /home/minicpm-models/mmproj-model-f16.gguf
        n-gpu-layers = auto
        reasoning = off
        [inkling]
        load-on-startup = true
        model = /home/minicpm-models/Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf
        mmproj = /home/minicpm-models/mmproj-F16.gguf
        n-gpu-layers = auto
        load-mode = mmap
        cache-type-k = q4_0
        cache-type-v = q4_0
        fit = on
        ubatch-size = 64
        temp = 1.0
        top-p = 1.0
        top-k = 0
        min-p = 0.0
      '';
      api-key = "minicpm-local";
      no-webui = true;
    };
  };
  systemd.services.llama-cpp = lib.mkIf config.services.llama-cpp.enable {
    serviceConfig = {
      ProtectHome = lib.mkForce "read-only";
      DevicePolicy = "closed";
      DeviceAllow = [
        "char-nvidiactl"
        "char-nvidia-caps"
        "char-nvidia-frontend"
        "char-nvidia-uvm"
      ];
    };
  };
  # Keep large build workspaces on the spacious /home partition.
  nix.settings.build-dir = "/home/nix-build";
  systemd.tmpfiles.rules = [
    "d /home/minicpm-models 0755 ${username} users -"
    "d /home/nix-build 0700 root root -"
    # NVIDIA saves VRAM here during suspend; keep it off the root partition.
    "d /home/nvidia-vram 0700 root root -"
    # --remember takes no username argument; seed the greeter's cache.
    "f /var/cache/tuigreet/lastuser 0600 greeter greeter - ${username}"
  ];


  time.hardwareClockInLocalTime = true;

  modules.theme = {
    enable = true;
    palette = "macchiato";
    accent = "mauve";
  };

  stylix = {
    enable = true;
    image = ../../config/wallpapers/${wallpaper};

    polarity = "dark";
    opacity.terminal = 1.0;
    cursor.package = pkgs.bibata-cursors;
    cursor.name = "Bibata-Modern-Ice";
    cursor.size = 24;
    fonts = {
      monospace = {
        package = pkgs.nerd-fonts.jetbrains-mono;
        name = "JetBrainsMono Nerd Font Mono";
      };
      sansSerif = {
        package = pkgs.montserrat;
        name = "Montserrat";
      };
      serif = {
        package = pkgs.montserrat;
        name = "Montserrat";
      };
      sizes = {
        applications = 12;
        terminal = 12;
        desktop = 11;
        popups = 12;
      };
    };
  };




  # Prefer working DNS servers over the router's unreliable DHCP DNS.
  networking.networkmanager.insertNameservers = [
    "1.1.1.1"
    "223.5.5.5"
  ];
  security = {
    sudo.wheelNeedsPassword = true;

    pam.services.hyprlock = {};
  };

  services.cloudflare-warp.enable = false;


  # Docker
  # Desktop services can start while NetworkManager connects in the background.
  systemd.services.NetworkManager-wait-online.enable = false;
  services.udisks2.enable = true;
  virtualisation.docker = {
    enable = true;
  };
  hardware.nvidia-container-toolkit.enable = true;

  # Extra Module Options
  drivers.amdgpu.enable = false;
  drivers.nvidia-prime = {
    enable = false;
    intelBusID = "";
    nvidiaBusID = "";
  };
  drivers.intel.enable = false;

  drivers.nvidia.enable = true;
  hardware.nvidia = {
    # Preserve GPU allocations across S3 sleep and restore them before clients.
    powerManagement.enable = true;
    moduleParams.nvidia.NVreg_TemporaryFilePath = "/home/nvidia-vram";
  };

  # Let NVIDIA restore VRAM and the active VT before logind signals wake
  # to Hypridle, which immediately asks Hyprland to power on the display.
  systemd.services.nvidia-resume.before =
    lib.mkIf (!config.hardware.nvidia.powerManagement.kernelSuspendNotifier) [
      "suspend.target"
    ];

  security.pam.services = {
    login.enableGnomeKeyring = true;

    polkit.enable = true;
  };

  services.gnome.at-spi2-core.enable = true;

  # Enable CUPS to print documents.
  services.printing.enable = false;

  # Enable touchpad support (enabled default in most desktopManager).
  # services.xserver.libinput.enable = true;

  # Define a user account. Don't forget to set a password with ‘passwd’.
  users.users."${username}" = {
    linger = true;
    isNormalUser = true;
    description = "${username}";
    extraGroups = [ "networkmanager" "wheel" ];
    packages = with pkgs; [
      #  thunderbird
    ];
    shell = pkgs.bashInteractive;
  };

  programs.codexDesktopLinux.enable = true;

  # Allow unfree packages
  nixpkgs = {
    config.allowUnfree = true;
    config.cudaSupport = false;
  };

  programs.nix-ld.enable = true;
  programs.nix-ld.libraries = with pkgs; [
    clang-tools
  ];

  # List packages installed in system profile. To search, run:
  # $ nix search wget
  environment.systemPackages = with pkgs; [
    brightnessctl
    acpi

    # coreutils
    # binutils

    # gcc
    # gnumake

    # system call monitoring
    strace # system call monitoring
    ltrace # library call monitoring
    lsof # list open files

    # system tools
    sysstat
    lm_sensors # for `sensors` command
    ethtool
    iftop
    pciutils # lspci
    usbutils # lsusb

  ];

  # Join the tailnet interactively with `tailscale up --accept-dns=false`.
  # Offer this host as an exit node without changing its own DNS or exit.
  services.tailscale = {
    useRoutingFeatures = "both";
    extraSetFlags = [
      "--operator=${username}"
      "--accept-dns=false"
      "--advertise-exit-node"
    ];
  };

  # Open ports in the firewall.
  # networking.firewall.allowedTCPPorts = [ ... ];
  # networking.firewall.allowedUDPPorts = [ ... ];
  # Or disable the firewall altogether.
  # networking.firewall.enable = false;

  # This value determines the NixOS release from which the default
  # settings for stateful data, like file locations and database versions
  # on your system were taken. It‘s perfectly fine and recommended to leave
  # this value at the release version of the first install of this system.
  # Before changing this value read the documentation for this option
  # (e.g. man configuration.nix or on https://nixos.org/nixos/options.html).
  system.stateVersion = "25.05"; # Did you read the comment?

}
