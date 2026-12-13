final: prev: {
  codex = final.callPackage ./codex-bin.nix {};
  # Keep the packaged ACP adapter on its paired nixpkgs CLI.
  codex-acp = prev.codex-acp.override {codex = prev.codex;};
}
