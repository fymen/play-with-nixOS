{ config, pkgs, ... }:
let
  inbounds = (builtins.fromJSON (builtins.readFile ./xray-template.json)).inbounds;
  reality = pkgs.lib.findFirst (i: i.tag == "reality") null inbounds;
  app = pkgs.runCommand "racknerd-monitor" {} ''
    mkdir -p "$out"
    cp ${./monitor.py} "$out/monitor.py"
    cp ${./monitor.html} "$out/index.html"
  '';
in {
  age.secrets.racknerd-aliases.file = ./secrets/aliases.age;
  systemd.services.racknerd-monitor = {
    restartTriggers = [ ./secrets/aliases.age ];
    description = "RackNerd read-only relay dashboard";
    wantedBy = [ "multi-user.target" ];
    after = [ "cf-relay-xray.service" ];
    path = [ pkgs.xray pkgs.systemd pkgs.iproute2 ];
    # Set only when the plan's monthly allowance is known. Xray measures
    # application traffic, not the provider's billable interface counters.
    environment.REALITY_PORT = toString reality.port;
    environment.MONTHLY_GIB = "0";
    serviceConfig = {
      ExecStart = "${pkgs.python3}/bin/python3 -I -B ${app}/monitor.py";
      LoadCredential = "aliases.json:${config.age.secrets.racknerd-aliases.path}";
      DynamicUser = true;
      StateDirectory = "racknerd-monitor";
      StateDirectoryMode = "0700";
      WorkingDirectory = "/var/lib/racknerd-monitor";
      UMask = "0077";
      Restart = "on-failure";
      RestartSec = 5;
      Nice = 10;
      CPUQuota = "12%";
      MemoryMax = "112M";
      TasksMax = 32;
      NoNewPrivileges = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectSystem = "strict";
      ProtectHome = true;
      ProtectKernelTunables = true;
      ProtectKernelModules = true;
      ProtectControlGroups = true;
      CapabilityBoundingSet = "";
      RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" "AF_NETLINK" ];
      IPAddressDeny = "any";
      IPAddressAllow = "localhost";
    };
  };
}
