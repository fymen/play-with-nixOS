{
  lib,
  release,
  fetchurl,
}:
fetchurl rec {
  pname = "strata-q4-lite-cuda13";
  version = release.componentVersion;

  url = "https://github.com/Niko1221/Strata/releases/download/v${release.version}/strata-q4-lite-${version}-linux-x86_64-cuda-cuda13.tar.gz";
  # Keep only the unpacked, signed component in the store.
  downloadToTemp = true;
  recursiveHash = true;
  hash = "sha256-NlbFvlWn2qvnl4SOdIAyoz91yJdr/NsYJJ9Bh0fIjUU=";
  postFetch = ''
    component="$out/share/strata/components/shapes/q4_lite/engine/${version}-linux-x86_64-cuda-cuda13"
    mkdir -p "$component"
    tar -xzf "$downloadedFile" -C "$component"
  '';

  meta = {
    description = "Strata main and q4-lite CUDA 13 engines for Qwen4";
    homepage = "https://github.com/Niko1221/Strata";
    license = with lib.licenses; [ mit nvidiaCudaRedist ];
    platforms = [ "x86_64-linux" ];
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
}
