#!/usr/bin/env bash
# Reproduce a fresh prepare using existing weights, without activating a service.
set -euo pipefail

if [[ $# != 2 ]]; then
  printf 'Usage: bash %s STRATA_QWEN4_EXECUTABLE WEIGHTS_DIR\n' "$0" >&2
  exit 2
fi
launcher=$(realpath -e -- "$1")
weights=$(realpath -e -- "$2")
case "${STRATA_ENGINE:-main}" in
  main) directory=control-main; context_flag=--max-context ;;
  q4-lite) directory=control; context_flag=--max-ctx ;;
  *) echo "Unknown STRATA_ENGINE" >&2; exit 2 ;;
esac
scratch=$(mktemp -d "$HOME/.strata-check-XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
export HOME="$scratch"
data="$HOME/.local/share/strata-qwen4"
mkdir -p "$data/models"
for weight in Qwen4-35B-A3B-Compact-v3.strata Qwen4-35B-A3B-PLE-Q4.gguf; do
  test -s "$weights/$weight"
  ln -s -- "$weights/$weight" "$data/models/$weight"
done

timeout --kill-after=5s 600s "$launcher" prepare
profile="$data/$directory/strata-qwen4-35b-a3b-compact.json"
jq -e --arg flag "$context_flag" '
  (.args | index($flag)) as $ctx |
  (.args | index("--kv")) as $kv |
  $ctx != null and $kv != null and
  .args[$ctx + 1] == "65536" and .args[$kv + 1] == "int8"
' "$profile" >/dev/null
tokenizer=$(jq -er '.tokenizer' "$profile")
[[ "$tokenizer" == "$data"/packs/*/tokenizer ]]
for file in vocab.json merges.txt token_type.json tokenizer.json chat_template.jinja; do
  test -s "$tokenizer/$file"
done
printf 'Isolated 65536/int8 profile and converted tokenizer verified.\n'
