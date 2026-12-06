{
  lib,
  stdenvNoCC,
  fetchurl,
  patchelf,
  stdenv,
}:
stdenvNoCC.mkDerivation rec {
  pname = "strata-control";
  version = "0.1.75.2";

  src = fetchurl {
    url = "https://github.com/Niko1221/Strata/releases/download/v0.2.28/strata-control-${version}-linux-x86_64.tar.gz";
    hash = "sha256-9kLAlmTW/E+4z+pZfZM1N8XPwGJqxBCIGzbxOZrkmYs=";
  };

  sourceRoot = ".";
  dontBuild = true;
  dontFixup = true;
  nativeBuildInputs = [ patchelf ];

  installPhase = ''
    runHook preInstall
    mkdir -p "$out/share/strata/control"
    cp -a . "$out/share/strata/control/"
    patchelf --set-interpreter '${stdenv.cc.bintools.dynamicLinker}' "$out/share/strata/control/python/bin/python3.12"
    patchShebangs --host "$out/share/strata/control/bin/strata"
    mkdir -p "$out/bin"
    ln -s "$out/share/strata/control/bin/strata" "$out/bin/strata"
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    export HOME="$TMPDIR/check-home"
    mkdir -p "$HOME"
    "$out/bin/strata" --version | grep -F '${version}'
    "$out/bin/strata" --help > /dev/null
    runHook postInstallCheck
  '';

  meta = {
    description = "Strata local model serving control runtime";
    homepage = "https://github.com/Niko1221/Strata";
    license = lib.licenses.mit;
    platforms = [ "x86_64-linux" ];
    mainProgram = "strata";
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
}
