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

    # A failed emacsclient connection never reaches the Lisp message handler.
    for command in bin/agent-shell-send bin/agent-shell-ask; do
      substituteInPlace "$command" \
        --replace-fail '2>&1)' '2>&1) || {
    printf "%s\n" "$result" >&2
    exit 1
}' \
        --replace-fail '# Check for errors (emacsclient error or nil return)
if echo "$result" | grep -q "^error\|^Lisp error"; then
    echo "ERROR: $result" >&2
    exit 1
fi

if [ "$result" = "nil" ]; then' 'if [ "$result" != "t" ]; then'
    done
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
