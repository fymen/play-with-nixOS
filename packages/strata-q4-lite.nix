{
  lib,
  stdenvNoCC,
  fetchurl,
}:
stdenvNoCC.mkDerivation rec {
  pname = "strata-q4-lite-cuda13";
  version = "0.1.75.1";

  src = fetchurl {
    url = "https://github.com/Niko1221/Strata/releases/download/v0.2.28/strata-q4-lite-${version}-linux-x86_64-cuda-cuda13.tar.gz";
    hash = "sha256-Yf1/FZbzZmX2FM5zxRqfEyGs9Z4s2Wjl4ewD6cI6dxk=";
  };

  sourceRoot = ".";
  dontBuild = true;
  # Preserve every file covered by the upstream component signature.
  dontFixup = true;

  installPhase = ''
    runHook preInstall
    component="$out/share/strata/components/shapes/q4_lite/engine/${version}-linux-x86_64-cuda-cuda13"
    mkdir -p "$component"
    cp -a . "$component/"
    runHook postInstall
  '';

  meta = {
    description = "Strata Q4 Lite CUDA 13 inference engine for NVIDIA GPUs";
    homepage = "https://github.com/Niko1221/Strata";
    license = with lib.licenses; [ mit nvidiaCudaRedist ];
    platforms = [ "x86_64-linux" ];
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
}
