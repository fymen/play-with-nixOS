{config, inputs, lib, pkgs, ...}: let
  relayCredential = config.age.secrets.relay-xray;
  tunnelCredential = config.age.secrets.relay-tunnel-token;
  xray = lib.getExe pkgs.xray;
  xrayConfig = "\${CREDENTIALS_DIRECTORY}/config.json";
  # Match the Linux x86_64 driver release pinned by Hermes.
  cuaDriver = pkgs.stdenvNoCC.mkDerivation {
    pname = "cua-driver";
    version = "0.52.0";
    src = pkgs.fetchurl {
      url = "https://github.com/trycua/cua/releases/download/cua-driver-rs-v0.52.0/cua-driver-rs-0.52.0-linux-x86_64-binary.tar.gz";
      hash = "sha256-VcmexBdxcLGkQKXv1B5Vusrh6f4lfJbc2eW4HvkIUDY=";
    };
    sourceRoot = ".";
    nativeBuildInputs = [pkgs.autoPatchelfHook];
    buildInputs = with pkgs; [libx11 libxi libxkbcommon stdenv.cc.cc.lib];
    dontBuild = true;
    installPhase = ''
      runHook preInstall
      install -Dm755 cua-driver "$out/bin/cua-driver"
      runHook postInstall
    '';
  };
  hermesDesktopPackages = with pkgs; [
    tigervnc
    xfwm4
    xfce4-panel
    xfdesktop
    xfce4-settings
    xfce4-terminal
    xfconf
    dbus
    xauth
    xdpyinfo
    setxkbmap
    xprop
    xsetroot
    xset
    chromium
    cuaDriver
  ];
  cuaDriverCommand = lib.getExe' cuaDriver "cua-driver";
  webappSettings = config.services.hermes-agent.settings.webapp;
  webappOrigin = "http://${webappSettings.host}:${toString webappSettings.port}";
  # Linux launch links check the browser's UID, which differs across root SSH forwarding.
  hermesWebappLink = pkgs.writeShellApplication {
    name = "hermes-webapp-link";
    runtimeInputs = [pkgs.curl pkgs.jq];
    text = ''
      if [[ ! -t 1 ]]; then
        echo "Run hermes-webapp-link in an interactive terminal (ssh -t)." >&2
        exit 1
      fi
      read -r token < ${lib.escapeShellArg "${config.services.hermes-agent.stateDir}/.hermes/webapp/session-token"}
      ticket=$(
        printf 'X-Hermes-Session-Token: %s\n' "$token" |
          curl --noproxy '*' --max-time 5 -fsS -X POST --header @- ${webappOrigin}/api/webapp/window-ticket |
          jq -er '.ticket | select(test("^[A-Za-z0-9_-]{43}$"))'
      )
      printf 'Open within 30 seconds: %s/webapp/launch#ticket=%s\n' ${webappOrigin} "$ticket"
    '';
  };
in {
  imports = [
    ./hardware-configuration.nix
    ../../system/system.nix
    inputs.hermes-agent.nixosModules.default
  ];

  networking = {
    hostName = "104-vps";
    useDHCP = false;
    useNetworkd = true;
    firewall.allowedTCPPorts = [22 443];
  };
  systemd.network = {
    links = {
      "10-wan" = {
        matchConfig.MACAddress = "52:54:bf:07:e9:ce";
        linkConfig = {Name = "ens7"; MTUBytes = 1450;};
      };
      "10-lan" = {
        matchConfig.MACAddress = "52:54:f3:11:b0:ea";
        linkConfig = {Name = "ens8"; MTUBytes = 1450;};
      };
    };
    networks = {
      "10-wan" = {
        matchConfig.Name = "ens7";
        address = ["104.233.232.14/26"];
        gateway = ["104.233.232.62"];
        dns = ["8.8.8.8"];
      };
      "10-lan" = {
        matchConfig.Name = "ens8";
        address = ["10.0.0.2/23"];
        linkConfig.RequiredForOnline = "no";
      };
    };
  };

  services = {
    hermes-agent = {
      enable = true;
      addToSystemPackages = true;
      extraPackages = hermesDesktopPackages;
      package = inputs.hermes-agent.packages.${pkgs.stdenv.hostPlatform.system}.minimal.override {
        version = "1.0.1";
      };
      settings = {
        model = {
          provider = "openai-codex";
          default = "gpt-6.3-astra";
        };
        agent = {
          reasoning_effort = "medium";
          # Stop after the normal retry budget instead of starting another cycle.
          auto_recovery_cycles = 0;
        };
        webapp = {
          enabled = true;
          host = "127.0.0.1";
          port = 9119;
        };
        bot_desktop.auto_start = true;
        computer_use.backend = "cua";
        browser = {
          executable_path = lib.getExe pkgs.chromium;
          headed = true;
        };
      };
    };

    qemuGuest.enable = true;
    resolved.enable = true;
    openssh = {
      enable = true;
      settings = {
        PasswordAuthentication = false;
        KbdInteractiveAuthentication = false;
        PermitRootLogin = "prohibit-password";
      };
    };
  };
  users.users.root.openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBjK6DOt7/zGUdDUpKTf1oB37+nZp8fiIBYcGAeDxS5y oscar@laptop"
    "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQDja/6Kp3VJgtZBiZAgSO5/s1Q6HLJ5c0QTWaHBQn3w1ylRdPUp9ETj8c884hVU+PcZjJK08CHNRhG7zXRUqY4CtpelcwPb6AykXxdD9nxtHncRNHRUM1EZXiLYnd8dho8MqYMfIloX4TA3c4tfSAVZZD0GrqvNAP1IN6FBAwDrlaXzV5ouNbklDoym+F6I4gsBCbxl7Vzm8IKBvlX1SX3Xu3Y15lScDpqHx4jO6CWkylzHjV31TMNxMnsoZMXiu68jV1pgSpon7kaz9zUcc3nXWEQbTENMTlTe4qdNBJ7M0NasHKnaUtOLAjys2lP2sAzUfb2VLxF11jxymz4BA9nUigH/sc8h4m5DnsFVnp/H2UpYKfSHb0JnqlKPomm8x+41DeOrhX4Db1iE7ueDTggkblAXQDEhSAkXwffVQBlF7mB7HIF3pIVhfl8roWxzzUMNF/5V3qDCMdibMm0X3+iXULThP7Hk/S2UdjaVUo/gHSlUDWKi64f8EJQfwlHgHS8= baiji@LAPTOP-N6GIM7FP"
  ];

  age.secrets = {
    relay-xray.file = ./secrets/xray.age;
    relay-tunnel-token.file = ./secrets/tunnel-token.age;
  };
  systemd.services = {
    hermes-agent = {
      environment.HERMES_CUA_DRIVER_CMD = cuaDriverCommand;
      restartTriggers = [
        (pkgs.writeText "hermes-settings.json" (builtins.toJSON config.services.hermes-agent.settings))
      ];
    };
    new-vps-xray = {
      description = "Xray relay";
      wantedBy = ["multi-user.target"];
      wants = ["network-online.target"];
      after = ["network-online.target"];
      restartTriggers = [relayCredential.file];
      serviceConfig = {
        DynamicUser = true;
        LoadCredential = "config.json:${relayCredential.path}";
        ExecStartPre = "${xray} run -test -format json -config ${xrayConfig}";
        ExecStart = "${xray} run -format json -config ${xrayConfig}";
        AmbientCapabilities = ["CAP_NET_BIND_SERVICE"];
        CapabilityBoundingSet = ["CAP_NET_BIND_SERVICE"];
        Restart = "on-failure";
        RestartSec = 5;
      };
    };
    new-vps-cloudflared = import ../../system/cloudflare-tunnel.nix {
      inherit lib pkgs;
      credential = tunnelCredential;
      description = "Cloudflare relay tunnel";
      after = [ "new-vps-xray.service" ];
      metricsAddress = "127.0.0.1:19191";
      hardening = false;
    };
  };

  environment.systemPackages = [pkgs.curl hermesWebappLink] ++ hermesDesktopPackages;
  environment.variables.HERMES_CUA_DRIVER_CMD = cuaDriverCommand;
  fonts.packages = [pkgs.dejavu_fonts];
  system.stateVersion = "26.11";
}
