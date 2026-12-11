{ pkgs, hermesPackage, officialPlugins }:
pkgs.writeShellApplication {
  name = "hermes-weixin-login";
  text = ''
    export PYTHONPATH=${officialPlugins}
    exec ${hermesPackage.hermesVenv}/bin/python3 -B ${./hermes-weixin-login.py} "$@"
  '';
}
