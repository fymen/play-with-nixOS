import ../../system/tsubasa.nix {
  name = "RackNerd";
  interface = "eth0";
  address = "23.238.90.9";
  tunnel = "10.93.0.1/24";
  secret = ./secrets/tsubasa.age;
}
