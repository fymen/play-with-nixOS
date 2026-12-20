{
  lib,
  stdenv,
  stdenvNoCC,
  fetchurl,
  makeWrapper,
  patchelf,
  ripgrep,
  fd,
}:
stdenvNoCC.mkDerivation rec {
  pname = "pi-coding-agent";
  version = "1.10.0";

  src = fetchurl {
    url = "https://github.com/earendil-works/pi/releases/download/v${version}/pi-linux-x64.tar.gz";
    hash = "sha256-nTq2PIj5l0t0UmsgZZL1Cy725YWKUBbRdKAjSyimvYI=";
  };

  nativeBuildInputs = [makeWrapper patchelf];
  dontBuild = true;
  # Keep the embedded Bun payload and the adjacent runtime assets intact.
  dontStrip = true;
  installPhase = ''
    runHook preInstall
    mkdir -p "$out/lib/pi"
    cp -r . "$out/lib/pi/"
    patchelf --set-interpreter ${stdenv.cc.bintools.dynamicLinker} "$out/lib/pi/pi"
    makeWrapper "$out/lib/pi/pi" "$out/bin/pi" \
      --prefix PATH : ${lib.makeBinPath [ripgrep fd]} \
      --set-default PI_SKIP_VERSION_CHECK 1 \
      --set-default PI_TELEMETRY 0
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    export HOME="$TMPDIR"
    test "$("$out/bin/pi" --version)" = "${version}"
    "$out/bin/pi" --help >/dev/null
    runHook postInstallCheck
  '';

  meta = {
    homepage = "https://github.com/earendil-works/pi";
    mainProgram = "pi";
    platforms = ["x86_64-linux"];
  };
}
