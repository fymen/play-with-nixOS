{
  pkgs,
  metaAgentShell ? (pkgs.emacsPackagesFor pkgs.emacs-pgtk).callPackage ../../packages/meta-agent-shell.nix {},
}:
pkgs.emacsWithPackagesFromUsePackage {
  config = ./emacs.org;
  defaultInitFile = true;
  alwaysEnsure = true;
  alwaysTangle = true;

  package = pkgs.emacs-pgtk;

  # Optionally provide extra packages not in the configuration file.
  extraEmacsPackages = epkgs: [
    (pkgs.callPackage ../../packages/pilish-grammars.nix {})
    (epkgs.treesit-grammars.with-grammars (grammars: with grammars; [
      tree-sitter-c tree-sitter-cpp tree-sitter-python tree-sitter-bash
      tree-sitter-json tree-sitter-nix tree-sitter-javascript
      tree-sitter-typescript tree-sitter-tsx tree-sitter-css tree-sitter-html
    ]))
  ];

  # Pin packages independently of the package archive.
  override = final: prev: {
    pilish = final.callPackage ../../packages/pilish.nix {};
    meta-agent-shell = metaAgentShell;
    ghostel = final.callPackage ../../packages/ghostel.nix {};
    rexel = final.callPackage ../../packages/rexel.nix {};
  };
}
