{
  agent-shell,
  fetchzip,
  lib,
  shell-maker,
  trivialBuild,
}:
trivialBuild {
  pname = "meta-agent-shell";
  version = "0.1.0-unstable-2026-03-15";

  src = fetchzip {
    url = "https://codeload.github.com/ElleNajt/meta-agent-shell/tar.gz/d1f4622b0f99105d7be2dd38a714fe7b9b5f49f5";
    extension = "tar.gz";
    hash = "sha256-T/+93gMm+L7O7gsqbT/kDXvJKy9AWVBy92nVrKCRmx8=";
  };

  packageRequires = [agent-shell shell-maker];

  postPatch = ''
    rm meta-agent-shell-test.el
    substituteInPlace meta-agent-shell.el \
      --replace-fail 'agent-shell--enqueue-request' 'agent-shell--prompt-queue-enqueue' \
      --replace-fail 'shell-maker-config' 'shell-maker--config' \
      --replace-fail '(or load-file-name buffer-file-name' '(or load-file-name'
  '';

  postInstall = ''
    elispDir=$(dirname "$(find "$out" -name meta-agent-shell.el -print -quit)")
    install -m644 meta-claude.md shared-tools.md agent-overview.md "$elispDir/"
    install -Dm755 -t "$out/bin" bin/*
    patchShebangs "$out/bin"
  '';

  meta = {
    description = "Coordinate multiple agent-shell sessions";
    homepage = "https://github.com/ElleNajt/meta-agent-shell";
    license = lib.licenses.gpl3Only;
  };
}
