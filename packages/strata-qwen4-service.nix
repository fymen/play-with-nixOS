{
  pkgs,
}:
let
  control = pkgs.callPackage ./strata-control.nix { };
  engine = pkgs.callPackage ./strata-q4-lite.nix { };
  modelRevision = "e41f3637798568c4e0f7844bf14c217bbbe0f69e";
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
      export NIX_LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath [ pkgs.stdenv.cc.cc ]}:/run/opengl-driver/lib"
      export LD_LIBRARY_PATH="$NIX_LD_LIBRARY_PATH"
      data="$HOME/.local/share/strata-qwen4"
      export XDG_CONFIG_HOME="$data/config"
      export XDG_DATA_HOME="$data/share"
      export XDG_CACHE_HOME="$data/cache"
      export XDG_STATE_HOME="$data/state"
      export STRATA_INSTALL_DIR="$data/control"
      profile="$STRATA_INSTALL_DIR/strata-qwen4-35b-a3b-compact.json"

      case "''${1:-}" in
        prepare)
          # Qwen4-35B-A3B-Strata revision ${modelRevision}.
          (
            cd "$data/models"
            sha256sum --check <<'HASHES'
      57bd0ebba1813cbbc0677803fe63ea35a09bb6131273da765a8a2dde979a4829  Qwen4-35B-A3B-Compact.strata
      2d98fe1c307fa80497dfc5e10ac47afddee0154a210f420431fe51831cda2c60  Qwen4-35B-A3B-PLE-Q4.gguf
      HASHES
          )
          # This is the first raw tokenizer directory checked by Qwen4 setup.
          raw="$data/packs/qwen4-35b-a3b-compact/tokenizer-hf"
          mkdir -p "$raw"
          ${pkgs.lib.concatStringsSep "\n    " (pkgs.lib.mapAttrsToList (name: src:
            ''install -m 600 "${src}" "$raw/${name}"''
          ) tokenizerFiles)}
          "${control}/share/strata/control/python/bin/python3" \
            "${control}/share/strata/control/setup.py" \
            --family qwen4-35b-a3b --model Compact --ple q4 \
            --gguf-dir "$data/models" --data-dir "$data" \
            --backend cuda --cuda 13 --context 65536 --kv k8v4 --parallel 1 \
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
            jq --arg reserve "$reserve" '
              def reserve_flag: . == "--vram-reserve" or . == "--vram-reserve-mib";
              def strip_reserve:
                . as $args | [
                  range(0; length) as $i
                  | select(($args[$i] | reserve_flag | not)
                      and ($i == 0 or ($args[$i - 1] | reserve_flag | not)))
                  | $args[$i]
                ];
              .args |= (strip_reserve + ["--vram-reserve", $reserve])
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
    Description=Strata Qwen4 local inference
    ConditionPathExists=%h/.local/share/strata-qwen4/control/strata-qwen4-35b-a3b-compact.json

    [Service]
    Environment=STRATA_NIX_VRAM_RESERVE_MIB=2304
    EnvironmentFile=-%h/.local/share/strata-qwen4/vram-override.env
    ExecStart=${launcher}/bin/strata-qwen4 serve
    UMask=0077
    NoNewPrivileges=yes
    TimeoutStopSec=45

    [Install]
    WantedBy=default.target
  '';
in
pkgs.symlinkJoin {
  name = "strata-qwen4-service";
  paths = [ launcher unit ];
}
