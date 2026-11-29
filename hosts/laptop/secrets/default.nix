{
  pkgs,
  inputs,
  config,
  username,
  ...
}: {
  environment.systemPackages = [
    pkgs.age
    inputs.agenix.packages.${pkgs.stdenv.hostPlatform.system}.default
  ];

  age.identityPaths = ["/etc/ssh/ssh_host_ed25519_key"];
  age.secrets."private.org" = {
    symlink = true;
    file = "${inputs.mysecrets}/private.age";

    name = ".private.org";
    path = "${config.users.users.${username}.home}/.private.org";
    mode = "0600";
    owner = username;
    group = "users";
  };

  age.secrets."misc.org" = {
    file = "${inputs.mysecrets}/misc.age";
    mode = "0600";
    owner = username;
  };

  age.secrets."bw" = {
    file = "${inputs.mysecrets}/bw.age";
    path = "${config.users.users.${username}.home}/.secrets/bw";
    mode = "0600";
    owner = username;
    group = "users";
  };

  environment.etc."agenix/misc.org".source = config.age.secrets."misc.org".path;
}
