{ config, inputs, lib, pkgs, ... }:
let
  xray = lib.getExe pkgs.xray;
  xrayConfig = "\${CREDENTIALS_DIRECTORY}/config.json";
in {
  imports = [
    ./hardware-configuration.nix
    ./disk-config.nix
    inputs.disko.nixosModules.disko
    ../../system/system.nix
    (import ../../system/relay-monitor {
      name = "relay-monitor";
      title = "104 VPS";
      aliases = ./secrets/aliases.age;
      port = 9092;
      realityPort = 443;
      websocket = false;
    })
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

  time.timeZone = "Asia/Shanghai";
  services = {
    qemuGuest.enable = true;
    resolved.enable = true;
    # Restore this machine's existing state before starting the daemon.
    tailscale = {
      enable = true;
      openFirewall = true;
    };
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

  users.groups.oscar.gid = 1002;
  users.groups.henry.gid = 1003;
  users.users.oscar = {
    isNormalUser = true;
    uid = 1002;
    group = "oscar";
    openssh.authorizedKeys.keys = [ (builtins.head config.users.users.root.openssh.authorizedKeys.keys) ];
  };
  users.users.henry = {
    isNormalUser = true;
    uid = 1003;
    group = "henry";
    hashedPasswordFile = config.age.secrets.henry.path;
  };

  age.secrets.henry.file = ./secrets/henry.age;
  age.secrets.relay-xray.file = ./secrets/xray.age;
  systemd.services.xray = {
    description = "104 VLESS REALITY relay";
    wantedBy = [ "multi-user.target" ];
    wants = [ "network-online.target" ];
    after = [ "network-online.target" ];
    restartTriggers = [ ./secrets/xray.age ];
    serviceConfig = {
      DynamicUser = true;
      LoadCredential = "config.json:${config.age.secrets.relay-xray.path}";
      ExecStartPre = "${xray} run -test -format json -config ${xrayConfig}";
      ExecStart = "${xray} run -format json -config ${xrayConfig}";
      AmbientCapabilities = [ "CAP_NET_BIND_SERVICE" ];
      CapabilityBoundingSet = [ "CAP_NET_BIND_SERVICE" ];
      NoNewPrivileges = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      PrivateTmp = true;
      Restart = "on-failure";
      RestartSec = 5;
    };
  };

  environment.systemPackages = [ pkgs.curl ];
  system.stateVersion = "26.11";
}
