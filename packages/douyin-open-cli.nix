{
  lib,
  stdenvNoCC,
  fetchurl,
  autoPatchelfHook,
  glibc,
}:
stdenvNoCC.mkDerivation rec {
  pname = "douyin-open-cli";
  version = "1.0.12";

  # Official release archive; checked against SHA256SUMS-1.0.12.
  src = fetchurl {
    url = "https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/${pname}-${version}-linux-amd64.tar.gz";
    hash = "sha256-qLCrWlCVePn89Pp1Oa+0kxpxvexF3XeFn9Qxa7bKfPE=";
  };

  sourceRoot = ".";
  nativeBuildInputs = [autoPatchelfHook];
  buildInputs = [glibc];
  dontBuild = true;

  installPhase = ''
    runHook preInstall
    install -Dm755 douyin-open-cli "$out/bin/douyin-open-cli"
    mkdir -p "$out/share/douyin-open-cli"
    cp -r skills "$out/share/douyin-open-cli/"
    # Deliberately omit .douyin-open-cli-install. Upstream requires this
    # receipt for self-updates; this is an unmanaged, immutable Nix install.
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    export HOME="$TMPDIR/check-home"
    export XDG_CONFIG_HOME="$HOME/.config"
    export XDG_CACHE_HOME="$HOME/.cache"
    export XDG_DATA_HOME="$HOME/.local/share"
    mkdir -p "$HOME"
    "$out/bin/douyin-open-cli" --version | grep -F '${version}'
    "$out/bin/douyin-open-cli" --help > /dev/null
    test -f "$out/share/douyin-open-cli/skills/douyin-open-cli/SKILL.md"
    test ! -e "$out/bin/.douyin-open-cli-install"
    runHook postInstallCheck
  '';

  meta = {
    description = "Official Douyin OpenAPI command line client";
    homepage = "https://developer.open-douyin.com/";
    # The official binary archive does not include a redistribution license.
    license = lib.licenses.unfree;
    platforms = ["x86_64-linux"];
    mainProgram = "douyin-open-cli";
    sourceProvenance = [lib.sourceTypes.binaryNativeCode];
  };
}
