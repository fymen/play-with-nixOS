{ config, pkgs, username, ... }:
let
  # The locked dae 2.1.1 predates the native API used by Zashboard.
  dae = pkgs.stdenvNoCC.mkDerivation {
    pname = "dae";
    version = "2.1.3";
    src = pkgs.fetchurl {
      url = "https://github.com/daeuniverse/dae/releases/download/v2.1.3/dae-linux-x86_64.tar.xz";
      hash = "sha256-c54iVyyp6hTBCQyIrSxUBU78wj1rNB67tXawQHI4L1w=";
    };
    sourceRoot = ".";
    dontStrip = true;
    installPhase = ''
      install -Dm755 usr/bin/dae "$out/bin/dae"
      mkdir -p "$out/share"
      cp -r usr/share/dae "$out/share/dae"
      cp etc/dae/example.dae "$out/share/dae/"
    '';
    meta.mainProgram = "dae";
  };

  release = "202612172205";
  rule = name: hash: pkgs.fetchurl {
    url = "https://github.com/Loyalsoldier/v2ray-rules-dat/releases/download/${release}/${name}";
    inherit name hash;
  };
  assets = pkgs.linkFarm "dae-rules-${release}" {
    "geoip.dat" = rule "geoip.dat" "sha256-zP+vedPXbgR0699cmrwzzWkS9ooiiYq93zLIwGPw7u8=";
    "geosite.dat" = rule "geosite.dat" "sha256-MHTP39/RLN6CJF9N4UzB/8Es3sjmd+BWp/OqM8Etqr4=";
  };
  credentials = "${config.users.users.${username}.home}/.config/dae";
  studio = import ../../packages/daestudio { inherit pkgs; };
  state = "/var/lib/daestudio";
  shared = {
    User = "daestudio";
    Group = "daestudio";
    StateDirectory = "daestudio";
    StateDirectoryMode = "0700";
    WorkingDirectory = state;
    UMask = "0077";
    ProtectHome = true;
    ProtectSystem = "strict";
    PrivateTmp = true;
    NoNewPrivileges = true;
    CapabilityBoundingSet = "";
  };
  # Read the panel's draft without root privileges. Only validated, guarded
  # copies in the private runtime directory are ever loaded by the core.
  prepare = pkgs.writeShellScript "dae-prepare" ''
    set -euo pipefail
    umask 077
    ${pkgs.util-linux}/bin/setpriv --reuid=daestudio --regid=daestudio --clear-groups \
      ${pkgs.coreutils}/bin/timeout 5 ${pkgs.coreutils}/bin/head -c 16777216 ${state}/config.dae |
      ${pkgs.python3}/bin/python3 -I ${./dae-policy.py} ${./routing.dae} ${./dae-direct.rules} ${pkgs.iproute2}/bin/ip > candidate.dae
    ${dae}/bin/dae validate -c /run/dae/candidate.dae
    ${pkgs.coreutils}/bin/mv candidate.dae config.dae
  '';
  start = pkgs.writeShellScript "dae-start" ''
    set -eu
    ${pkgs.util-linux}/bin/mount --make-rprivate /
    ${pkgs.util-linux}/bin/mount -t bpf -o mode=700 bpf /sys/fs/bpf
    ${prepare}
    exec ${dae}/bin/dae run --disable-sudo --disable-pidfile -c /run/dae/config.dae
  '';
  reload = pkgs.writeShellScript "dae-reload" ''
    set -eu
    ${pkgs.coreutils}/bin/cp config.dae previous.dae
    ${prepare}
    if ! ${dae}/bin/dae reload "$MAINPID"; then
      ${pkgs.coreutils}/bin/mv previous.dae config.dae
      exit 1
    fi
    ${pkgs.coreutils}/bin/unlink previous.dae
  '';
in
{
  environment.systemPackages = [ dae ];
  users.groups.daestudio = { };
  users.users.daestudio = {
    isSystemUser = true;
    group = "daestudio";
  };

  security.polkit.extraConfig = ''
    polkit.addRule(function(action, subject) {
      if (subject.user === "daestudio" &&
          action.id === "org.freedesktop.systemd1.manage-units" &&
          action.lookup("unit") === "dae.service" &&
          ["start", "stop", "reload"].indexOf(action.lookup("verb")) >= 0)
        return polkit.Result.YES;
    });
  '';

  systemd.services.daestudio-init = {
    description = "Initialize DaeStudio from the local US 03 credential once";
    unitConfig = {
      ConditionPathExists = "!${state}/state.json";
      RequiresMountsFor = credentials;
    };
    serviceConfig = shared // {
      Type = "oneshot";
      LoadCredential = [
        "us:${credentials}/us03.sub"
        "password:${credentials}/studio-password"
      ];
      ExecStart = "${studio}/bin/daestudio-seed ${./routing.dae}";
    };
  };

  systemd.services.dae = {
    description = "dae transparent routing on eno1";
    wantedBy = [ "multi-user.target" ];
    requires = [ "daestudio-init.service" ];
    wants = [ "network-online.target" ];
    after = [ "network-online.target" "sys-subsystem-net-devices-eno1.device" "daestudio-init.service" ];
    environment.DAE_LOCATION_ASSET = "${assets}";
    serviceConfig = {
      PrivateMounts = true;
      PrivateTmp = true;
      ProtectHome = true;
      RuntimeDirectory = "dae";
      RuntimeDirectoryMode = "0700";
      WorkingDirectory = "/run/dae";
      ExecStart = start;
      ExecReload = reload;
      Restart = "on-failure";
      RestartSec = "10s";
      TimeoutStopSec = "15s";
      LimitMEMLOCK = "infinity";
    };
  };

  systemd.services.daestudio = {
    description = "DaeStudio local control panel";
    wantedBy = [ "multi-user.target" ];
    requires = [ "daestudio-init.service" ];
    after = [ "dae.service" "daestudio-init.service" ];
    # DaeStudio runs curl directly for remote subscription downloads.
    path = [ pkgs.systemd pkgs.curl ];
    environment.CURL_CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt";
    environment.DAE_LOCATION_ASSET = "${assets}";
    serviceConfig = shared // {
      ExecStart = "${studio}/bin/daestudio -listen 127.0.0.1:19528 -data ${state} -config ${state}/config.dae -dae-bin ${dae}/bin/dae";
      Restart = "on-failure";
      RestartSec = "5s";
    };
  };
}
