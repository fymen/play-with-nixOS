{
  lib,
  stdenv,
  stdenvNoCC,
  fetchurl,
  glibc,
  pam,
  patchelf,
}: let
  releaseCommit = "fd6318a2a8b1aeb29f554dc25d55aaaa8febbdb0";
in
  stdenvNoCC.mkDerivation {
    pname = "rex";
    version = "1.0.1";

    src = fetchurl {
      url = "https://dl.superlogical.com/releases/rex/stable/${releaseCommit}/rex-linux-amd64.tar.gz";
      hash = "sha256-XtvQI+g3uIzDdrVHrAyECAkZMLphy5QeW0KdoeIqGaw=";
    };

    sourceRoot = ".";
    nativeBuildInputs = [patchelf];
    dontBuild = true;
    dontStrip = true;
    # Rex loads PAM by name. RPATH shrinking would drop the PAM directory.
    dontPatchELF = true;

    installPhase = ''
      runHook preInstall
      install -Dm755 rex "$out/bin/rex"
      runHook postInstall
    '';

    postInstall = ''
      # Upstream applies RPATH before changing the interpreter to avoid corrupting the ELF.
      patchelf --set-rpath "${lib.makeLibraryPath [glibc pam]}" "$out/bin/rex"
      patchelf --set-interpreter "$(cat ${stdenv.cc}/nix-support/dynamic-linker)" "$out/bin/rex"
    '';

    meta = {
      description = "Superlogical Rex terminal multiplexer server and CLI";
      homepage = "https://www.superlogical.com/rex";
      license = lib.licenses.unfree;
      platforms = ["x86_64-linux"];
      mainProgram = "rex";
      sourceProvenance = [lib.sourceTypes.binaryNativeCode];
    };
  }
