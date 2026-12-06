{
  lib,
  stdenvNoCC,
  fetchurl,
}:
stdenvNoCC.mkDerivation rec {
  pname = "yxer";
  version = "3.2.39";

  # @yixiaoermail/cli's yxerDownloadRootUrl and versioned checksums.txt.
  src = fetchurl {
    url = "https://yixiaoer-lite-asserts.tos-cn-shanghai.volces.com/yxer/releases/v${version}/yxer-cli-${version}-linux-amd64.tar.gz";
    hash = "sha256-GF32xfGbO9PVoncYcFYsLhXxuAFCVNnDqY7BhpB+iWM=";
  };

  sourceRoot = ".";
  dontBuild = true;

  installPhase = ''
    runHook preInstall
    # The release is a static Go binary; no npm postinstall or Node launcher.
    install -Dm755 yxer "$out/bin/yxer"
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    # Never inspect or modify the user's ~/.yxer credentials during checks.
    export HOME="$TMPDIR/check-home"
    export XDG_CONFIG_HOME="$HOME/.config"
    export XDG_CACHE_HOME="$HOME/.cache"
    export XDG_DATA_HOME="$HOME/.local/share"
    mkdir -p "$HOME"
    "$out/bin/yxer" --version | grep -F '"version":"${version}"'
    "$out/bin/yxer" --help > /dev/null
    runHook postInstallCheck
  '';

  meta = {
    description = "Yixiaoer multi-platform content distribution CLI";
    homepage = "https://www.npmjs.com/package/@yixiaoermail/cli";
    license = lib.licenses.unfree; # The npm package declares UNLICENSED.
    platforms = ["x86_64-linux"];
    mainProgram = "yxer";
    sourceProvenance = [lib.sourceTypes.binaryNativeCode];
  };
}
