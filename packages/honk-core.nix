{ pkgs }:
pkgs.stdenvNoCC.mkDerivation rec {
  pname = "honk-core";
  version = "0.1.0-beta.7";
  src = pkgs.fetchurl {
    name = "honk.tar.gz";
    url = "https://github.com/daeuniverse/honk/releases/download/v${version}/honk-core-v${version}-x86_64-unknown-linux-musl-full.tar.gz";
    hash = "sha256-nz0iSo3OOPfhUcYUB6tu3bPHoYJ18T6zdDMCsaEgxmw=";
  };
  dontStrip = true;
  installPhase = ''
    install -Dm755 honk-core "$out/bin/honk-core"
    mkdir -p "$out/share/doc/honk-core"
    cp -r LICENSE README.md doona doona-lite "$out/share/doc/honk-core/"
  '';
  doInstallCheck = true;
  installCheckPhase = ''
    "$out/bin/honk-core" --version | grep -F 'v${version}'
  '';
  meta = {
    mainProgram = "honk-core";
    platforms = [ "x86_64-linux" ];
  };
}
