# Only the broker processes receive credentials. Neither model sees a signing key.
{ lib, pkgs, username, ... }:
let
  roles = [ "developer" "reviewer" "maintainer" ];
  names = f: lib.listToAttrs (map (role: lib.nameValuePair "agent-${role}" (f role)) roles);
  runtime = builtins.path {
    path = ../scripts;
    name = "maintenance-app-brokers";
    filter = path: type: type == "regular" && builtins.elem (builtins.baseNameOf path) [
      "issue_implementation.py"
      "github_broker.py" "github_roles.py" "agent_scope.py" "agent_release.py" "issue_lifecycle.py"
    ];
  };
in
{
  users.groups = names (_: { });
  users.users = names (role: {
    isSystemUser = true;
    group = "agent-${role}";
    home = "/var/empty";
  });
  systemd.sockets = names (role: {
    description = "Private ${role} socket for play-with-nixOS";
    wantedBy = [ "sockets.target" ];
    socketConfig = {
      ListenStream = "/run/play-with-nixos-${role}.sock";
      SocketUser = username;
      SocketMode = "0600";
      RemoveOnStop = true;
    };
  });
  systemd.services = names (role: {
    description = "Isolated GitHub App for play-with-nixOS (${role})";
    requires = [ "agent-${role}.socket" ];
    after = [ "agent-${role}.socket" "network.target" ];
    path = [ pkgs.openssl ] ++ lib.optional (role == "developer") pkgs.git;
    serviceConfig = {
      User = "agent-${role}";
      Group = "agent-${role}";
      ExecStart = "${pkgs.python3}/bin/python3 -IB ${runtime}/github_broker.py ${role} ${username}";
      LoadCredentialEncrypted = "github-${role}:/etc/credstore.encrypted/play-with-nixos-${role}.cred";
      Restart = "on-failure";
      RestartSec = 5;
      UMask = "0077";
      LimitCORE = 0;
      NoNewPrivileges = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      ProtectProc = "invisible";
      ProtectKernelTunables = true;
      ProtectKernelModules = true;
      ProtectControlGroups = true;
      RestrictSUIDSGID = true;
      RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
      CapabilityBoundingSet = "";
      InaccessiblePaths = [ "-/etc/credstore" "-/etc/credstore.encrypted" "-/run/secrets" ];
    };
  });
}
