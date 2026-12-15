{
  pkgs,
}:
let
  release = {
    version = "0.2.30";
    componentVersion = "0.1.79";
  };
  control = pkgs.callPackage ./strata-control.nix { inherit release; };
  engine = pkgs.callPackage ./strata-q4-lite.nix { inherit release; };
  modelRevision = "7075570aadec5c33168c9295521d032bc2b83c48";
  tokenizerFiles = pkgs.lib.mapAttrs (name: hash: pkgs.fetchurl {
    url = "https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata/resolve/${modelRevision}/tokenizer/${name}";
    inherit name hash;
  }) {
    # Sizes and hashes are checked again by Strata's Qwen4 tokenizer discovery.
    "tokenizer.json" = "sha256-rPuLXxrv5bZwXLM/S9guBSXvzWwmZY8moVOXaWmDJi4=";
    "tokenizer_config.json" = "sha256-MW7KgHW+3bB6ezE1feJS0KIIueVQ1E7HI0WeRsja/ak=";
    "chat_template.jinja" = "sha256-M9j+HLxJszIK9K/lSwC5yxTb8mdF4ihPpgG79G65WOA=";
    "generation_config.json" = "sha256-/XrtpLHFwjyAOBqzKga95modqaAmajrnXv9zlcg6Cfw=";
  };
  launcher = pkgs.writeShellApplication {
    name = "strata-qwen4";
    runtimeInputs = [ pkgs.coreutils pkgs.jq ];
    text = ''
      umask 077
      export PATH="$PATH:/run/current-system/sw/bin"
      export STRATA_CONTROL_INSTALL=1 STRATA_NO_ACQUIRE=1
      export STRATA_COMPONENTS_DIR="${engine}/share/strata/components"
      export NIX_LD="${pkgs.stdenv.cc.bintools.dynamicLinker}"
      export NIX_LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath [ pkgs.stdenv.cc.cc pkgs.zlib ]}:/run/opengl-driver/lib"
      export LD_LIBRARY_PATH="$NIX_LD_LIBRARY_PATH"
      data="$HOME/.local/share/strata-qwen4"
      export XDG_CONFIG_HOME="$data/config"
      export XDG_DATA_HOME="$data/share"
      export XDG_CACHE_HOME="$data/cache"
      export XDG_STATE_HOME="$data/state"
      case "''${STRATA_ENGINE:-main}" in
        main)
          export STRATA_QWEN4_ON_MAIN=1 STRATA_INSTALL_DIR="$data/control-main"
          reserve_flag=--vram-reserve-mib
          ;;
        q4-lite)
          export STRATA_QWEN4_ON_MAIN=0 STRATA_INSTALL_DIR="$data/control"
          reserve_flag=--vram-reserve
          ;;
        *) echo "STRATA_ENGINE must be main or q4-lite" >&2; exit 2 ;;
      esac
      profile="$STRATA_INSTALL_DIR/strata-qwen4-35b-a3b-compact.json"

      case "''${1:-}" in
        prepare)
          # Qwen4-35B-A3B-Strata revision ${modelRevision}.
          (
            cd "$data/models"
            sha256sum --check <<'HASHES'
      8719b8a8062958b26345759020c6f72317ef1a1acd83df2387ca032cf226cbf7  Qwen4-35B-A3B-Compact-v3.strata
      2d98fe1c307fa80497dfc5e10ac47afddee0154a210f420431fe51831cda2c60  Qwen4-35B-A3B-PLE-Q4.gguf
      HASHES
          )
          # Control 0.1.79 expects the unversioned name for both generations.
          weights="$data/packs/compact-v3"
          mkdir -p "$weights"
          ln -sfnT "$data/models/Qwen4-35B-A3B-Compact-v3.strata" "$weights/Qwen4-35B-A3B-Compact.strata"
          ln -sfnT "$data/models/Qwen4-35B-A3B-PLE-Q4.gguf" "$weights/Qwen4-35B-A3B-PLE-Q4.gguf"
          # This is the first raw tokenizer directory checked by Qwen4 setup.
          raw="$data/packs/qwen4-35b-a3b-compact/tokenizer-hf"
          mkdir -p "$raw"
          ${pkgs.lib.concatStringsSep "\n    " (pkgs.lib.mapAttrsToList (name: src:
            ''install -m 600 "${src}" "$raw/${name}"''
          ) tokenizerFiles)}
          # Control treats even local converter subprocesses as acquisition.
          # Permit them only in a network-isolated prepare process.
          prepare_cmd=()
          if [[ "$STRATA_QWEN4_ON_MAIN" == 1 ]]; then
            prepare_cmd=(${pkgs.util-linux}/bin/unshare --user --map-root-user --net env -u STRATA_NO_ACQUIRE)
          fi
          "''${prepare_cmd[@]}" "${control}/share/strata/control/python/bin/python3" \
            "${control}/share/strata/control/setup.py" \
            --family qwen4-35b-a3b --model Compact --ple q4 \
            --gguf-dir "$weights" --data-dir "$data" \
            --backend cuda --cuda 13 --context 65536 --kv int8 --parallel 1 \
            --vision no --mtp off --loop off --effort off \
            --host 127.0.0.1 --port 8095 --no-browser --no-start --yes
          if ! tokenizer="$(jq -er '.tokenizer | select(type == "string" and length > 0)' "$profile")"; then
            printf 'Strata prepare: no tokenizer directory in profile: %s\n' "$profile" >&2
            exit 1
          fi
          for file in vocab.json merges.txt token_type.json tokenizer.json chat_template.jinja; do
            if [[ ! -s "$tokenizer/$file" ]]; then
              printf 'Strata prepare: missing or empty tokenizer file: %s\n' "$tokenizer/$file" >&2
              exit 1
            fi
          done
          printf 'Strata prepare: verified tokenizer files in %s\n' "$tokenizer"
          ;;
        serve)
          reserve="''${STRATA_NIX_VRAM_RESERVE_MIB:-}"
          if [[ -n "$reserve" ]]; then
            [[ "$reserve" =~ ^[0-9]+$ ]] || {
              printf 'STRATA_NIX_VRAM_RESERVE_MIB must be an integer\n' >&2
              exit 2
            }
            temp="$(mktemp "$profile.XXXXXX")"
            trap 'rm -f -- "$temp"' EXIT
            jq --arg reserve "$reserve" --arg flag "$reserve_flag" '
              def reserve_flag: . == "--vram-reserve" or . == "--vram-reserve-mib";
              def strip_reserve:
                . as $args | [
                  range(0; length) as $i
                  | select(($args[$i] | reserve_flag | not)
                      and ($i == 0 or ($args[$i - 1] | reserve_flag | not)))
                  | $args[$i]
                ];
              .args |= (strip_reserve + [$flag, $reserve])
              | if has("user_args") then .user_args |= strip_reserve else . end
            ' "$profile" > "$temp"
            mv -f -- "$temp" "$profile"
            trap - EXIT
          fi
          exec "${control}/bin/strata" serve --profile "$profile" \
            --host 127.0.0.1 --port 8095 --parallel 1 --offline "''${@:2}"
          ;;
        *)
          printf 'Usage: strata-qwen4 {prepare|serve}\n' >&2
          exit 2
          ;;
      esac
    '';
  };
  unit = pkgs.writeTextDir "share/systemd/user/strata-qwen4.service" ''
    [Unit]
    Description=Strata ${release.version} Qwen4 local inference
    ConditionPathExists=|%h/.local/share/strata-qwen4/control-main/strata-qwen4-35b-a3b-compact.json
    ConditionPathExists=|%h/.local/share/strata-qwen4/control/strata-qwen4-35b-a3b-compact.json

    [Service]
    Environment=STRATA_NIX_VRAM_RESERVE_MIB=2304
    EnvironmentFile=-%h/.local/share/strata-qwen4/vram-override.env
    EnvironmentFile=-%h/.local/share/strata-qwen4/engine.env
    ExecStart=${launcher}/bin/strata-qwen4 serve
    UMask=0077
    NoNewPrivileges=yes
    TimeoutStopSec=45

    [Install]
    WantedBy=default.target
  '';
in
pkgs.symlinkJoin {
  pname = "strata-qwen4-service";
  inherit (release) version;
  paths = [ launcher unit ];
}
