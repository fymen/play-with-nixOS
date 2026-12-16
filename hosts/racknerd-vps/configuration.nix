{
  config,
  lib,
  pkgs,
  ...
}: let
  publicIPv4 = "23.238.90.9";
  directRelay = (builtins.fromJSON (builtins.readFile ./cloudflare.json)).direct_ipv6;
  xrayInbounds = (builtins.fromJSON (builtins.readFile ./xray-template.json)).inbounds;
  relayInbound = lib.findFirst (inbound: inbound.tag == "websocket") null xrayInbounds;
  realityInbound = lib.findFirst (inbound: inbound.tag == "reality") null xrayInbounds;
in {
  imports = [./hardware-configuration.nix ../../system/system.nix];
  boot.kernelModules = ["tcp_bbr" "sch_fq"];
  boot.kernel.sysctl = {
    "net.core.default_qdisc" = "fq";
    "net.ipv4.tcp_congestion_control" = "bbr";
  };

  networking = {
    hostName = "racknerd-vps";
    useDHCP = false;
    interfaces.eth0.ipv4.addresses = [
      {
        address = publicIPv4;
        prefixLength = 26;
      }
    ];
    interfaces.eth0.ipv6.addresses = [
      {
        address = directRelay.content;
        prefixLength = 64;
      }
    ];
    defaultGateway = "23.238.90.1";
    defaultGateway6 = {
      address = "2607:9d00:2000:0307::1";
      interface = "eth0";
    };
    nameservers = ["8.8.8.8" "8.8.4.4"];
    # This server has static networking and no dynamic DNS clients.
    resolvconf.enable = false;
    firewall.allowedTCPPorts = [22];
    firewall.extraCommands = ''
      iptables -A nixos-fw -i eth0 -d ${publicIPv4} -p tcp --dport ${toString realityInbound.port} -j nixos-fw-accept
      ip6tables -A nixos-fw -i eth0 -d ${directRelay.content} -p tcp --dport 443 -j nixos-fw-accept
    '';
  };
  environment.etc."resolv.conf".text = ''
    nameserver 8.8.8.8
    nameserver 8.8.4.4
  '';
  time.timeZone = "Asia/Shanghai";
  services.openssh = {
    enable = true;
    settings = {
      PermitRootLogin = "prohibit-password";
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
    };
  };
  services.caddy = {
    enable = true;
    globalConfig = ''
      auto_https disable_redirects
      servers {
        protocols h1 h2
      }
    '';
    virtualHosts.${directRelay.name} = {
      # Caddy adds brackets to the listener and uses the raw host for ACME.
      listenAddresses = [directRelay.content];
      extraConfig = ''
        tls {
          issuer acme {
            disable_http_challenge
          }
        }
        handle ${relayInbound.streamSettings.wsSettings.path} {
          reverse_proxy ${relayInbound.listen}:${toString relayInbound.port}
        }
        handle {
          respond 404
        }
      '';
    };
  };
  users.users.root.openssh.authorizedKeys.keys = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBjK6DOt7/zGUdDUpKTf1oB37+nZp8fiIBYcGAeDxS5y oscar@laptop"
  ];
  age.secrets = {
    cf-relay-xray.file = ./secrets/xray.age;
    cf-relay-token.file = ./secrets/tunnel-token.age;
  };
  systemd.services.cf-relay-xray = {
    description = "Cloudflare relay Xray";
    wantedBy = ["multi-user.target"];
    wants = ["network-online.target"];
    after = ["network-online.target"];
    restartTriggers = [./xray-template.json config.age.secrets.cf-relay-xray.file];
    script = ''
      umask 077
      ${pkgs.jq}/bin/jq --arg publicIPv4 "${publicIPv4}" \
        --slurpfile secret "$CREDENTIALS_DIRECTORY/clients.json" '
          (.inbounds[] | select(.tag == "websocket")).settings.clients = $secret[0].clients
          | (.inbounds[] | select(.tag == "reality")) |= (
              .listen = $publicIPv4
              | .settings.clients = ($secret[0].clients | map(. + {flow: "xtls-rprx-vision"}))
              | .streamSettings.realitySettings.privateKey = $secret[0].reality.privateKey
              | .streamSettings.realitySettings.shortIds = $secret[0].reality.shortIds
            )
        ' \
        ${./xray-template.json} > "$RUNTIME_DIRECTORY/config.json"
      ${pkgs.xray}/bin/xray run -test -config "$RUNTIME_DIRECTORY/config.json"
      exec ${pkgs.xray}/bin/xray run -config "$RUNTIME_DIRECTORY/config.json"
    '';
    serviceConfig = {
      DynamicUser = true;
      LoadCredential = "clients.json:${config.age.secrets.cf-relay-xray.path}";
      RuntimeDirectory = "cf-relay-xray";
      RuntimeDirectoryMode = "0700";
      AmbientCapabilities = ["CAP_NET_BIND_SERVICE"];
      CapabilityBoundingSet = ["CAP_NET_BIND_SERVICE"];
      Restart = "on-failure";
      RestartSec = 5;
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = true;
      PrivateTmp = true;
    };
  };
  systemd.services.cf-relay-tunnel = import ../../system/cloudflare-tunnel.nix {
    inherit lib pkgs;
    credential = config.age.secrets.cf-relay-token;
    description = "Cloudflare relay tunnel";
  };
  environment.systemPackages = with pkgs; [curl jq vim];
  nix.settings.max-jobs = 1;
  system.stateVersion = "26.05";
}
