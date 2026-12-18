{ inputs, pkgs, ... }:

{
  environment.systemPackages = [
    pkgs.age
    inputs.agenix.packages.${pkgs.stdenv.hostPlatform.system}.default
  ];

  # Add secrets only after encrypting them for the Vivobook host key.
  age.identityPaths = [ "/etc/ssh/ssh_host_ed25519_key" ];
}
