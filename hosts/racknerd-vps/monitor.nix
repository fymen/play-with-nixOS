{ lib, ... }:
let
  inbounds = (builtins.fromJSON (builtins.readFile ./xray-template.json)).inbounds;
  reality = lib.findFirst (i: i.tag == "reality") null inbounds;
in {
  imports = [
    (import ../../system/relay-monitor {
      name = "racknerd-monitor";
      title = "RackNerd";
      aliases = ./secrets/aliases.age;
      port = 9091;
      realityPort = reality.port;
      websocket = true;
    })
  ];
}
