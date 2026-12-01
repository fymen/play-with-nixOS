{config, lib, pkgs, ...}: let
  relayCredential = config.age.secrets.relay-xray;
  tunnelCredential = config.age.secrets.relay-tunnel-token;
  xray = lib.getExe pkgs.xray;
  xrayConfig = "\${CREDENTIALS_DIRECTORY}/config.json";
in {
  imports = [./hardware-configuration.nix ../../system/system.nix];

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
  ];

  age.secrets = {
    relay-xray.file = ./secrets/xray.age;
    relay-tunnel-token.file = ./secrets/tunnel-token.age;
  };
  systemd.services = {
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
    new-vps-cloudflared = {
      description = "Cloudflare relay tunnel";
      wantedBy = ["multi-user.target"];
      wants = ["network-online.target"];
      after = ["network-online.target" "new-vps-xray.service"];
      restartTriggers = [tunnelCredential.file];
      serviceConfig = {
        DynamicUser = true;
        LoadCredential = "token:${tunnelCredential.path}";
        ExecStart = "${lib.getExe pkgs.cloudflared} tunnel --no-autoupdate --protocol auto --metrics 127.0.0.1:19191 run --token-file \${CREDENTIALS_DIRECTORY}/token";
        Restart = "on-failure";
        RestartSec = 5;
      };
    };
  };

  environment.systemPackages = with pkgs; [curl];
  system.stateVersion = "26.11";
}
