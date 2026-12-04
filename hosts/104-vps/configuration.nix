{config, inputs, lib, pkgs, ...}: let
  relayCredential = config.age.secrets.relay-xray;
  tunnelCredential = config.age.secrets.relay-tunnel-token;
  xray = lib.getExe pkgs.xray;
  xrayConfig = "\${CREDENTIALS_DIRECTORY}/config.json";
in {
  imports = [
    ./hardware-configuration.nix
    ../../system/system.nix
    inputs.comin.nixosModules.comin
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
    comin = {
      enable = true;
      remotes = [{
        name = "origin";
        url = "https://github.com/fymen/play-with-nixOS.git";
        branches.main.name = "deploy/104-vps";
      }];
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

  environment.systemPackages = with pkgs; [curl];
  system.stateVersion = "26.11";
}
