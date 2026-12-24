import ../../system/tsubasa.nix {
  name = "Oracle";
  interface = "ens3";
  address = "10.0.0.247";
  tunnel = "10.94.0.1/24";
  secret = ./secrets/tsubasa.age;
}
