{
  fetchurl,
  installShellFiles,
  lib,
  stdenvNoCC,
}:
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "codex";
  version = "0.177.3";

  src = fetchurl {
    url = "https://registry.npmjs.org/@openai/codex/-/codex-${finalAttrs.version}-linux-x64.tgz";
    hash = "sha512-l6avzBA53njl5CfebGNa2PN/sYb7QrNMgb598P9SRgpGmemNGVrt3IeW8Ov4ZCsZdMzkoZvl897mBzR+RjzRmg==";
  };

  nativeBuildInputs = [installShellFiles];
  dontBuild = true;
  dontStrip = true;
  dontPatchELF = true;

  installPhase = ''
    runHook preInstall
    mkdir -p "$out"
    cp -a vendor/x86_64-unknown-linux-musl/. "$out/"
    # The daemon compares bin/codex with the running executable. Keep it unwrapped.
    installShellCompletion --cmd codex \
      --bash <("$out/bin/codex" completion bash) \
      --fish <("$out/bin/codex" completion fish) \
      --zsh <("$out/bin/codex" completion zsh)
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    cmp vendor/x86_64-unknown-linux-musl/bin/codex "$out/bin/codex"
    test -x "$out/codex-resources/bwrap"
    test -x "$out/codex-path/rg"
    "$out/bin/codex" --version | grep -Fx "codex-cli ${finalAttrs.version}"
  '';

  meta = {
    description = "OpenAI Codex CLI official binary";
    homepage = "https://github.com/openai/codex";
    license = lib.licenses.asl20;
    mainProgram = "codex";
    platforms = ["x86_64-linux"];
  };
})
