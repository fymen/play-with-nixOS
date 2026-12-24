#!/usr/bin/env bash
# Canonical comparison key only. Preserve the original SSH destination for the CLI.
set -euo pipefail
endpoint=$1
if [[ $endpoint == *@* ]]; then
  [[ ${endpoint%%@*} =~ ^[A-Za-z0-9_.][A-Za-z0-9_.-]*$ ]] || exit 1
  endpoint=${endpoint#*@}
fi
name=${endpoint,,}
if [[ $name =~ ^[a-z0-9_][a-z0-9_.-]*$ ]]; then
  printf '%s' "${name%.}"
  exit 0
fi
if [[ $name == \[*\] ]]; then
  name=${name:1:-1}
fi
[[ $name =~ ^[0-9a-f:]+$ && $name == *:* && $name != *:::* ]] || exit 1
# Split at most once at ::, then expand into eight four-digit groups.
if [[ $name == *::* ]]; then
  left=${name%%::*}
  right=${name#*::}
  [[ $right != *::* ]] || exit 1
else
  left=$name
  right=
fi
[[ $left != :* && $left != *: && $right != :* && $right != *: ]] || exit 1
IFS=: read -ra head <<< "$left"
IFS=: read -ra tail <<< "$right"
gap=$((8 - ${#head[@]} - ${#tail[@]}))
if [[ $name == *::* ]]; then
  ((gap > 0)) || exit 1
else
  ((gap == 0)) || exit 1
fi
for ((i=0; i<gap; i++)); do head+=(0); done
key=
for field in "${head[@]}" "${tail[@]}"; do
  [[ $field =~ ^[a-f0-9]{1,4}$ ]] || exit 1
  printf -v key '%s%04x' "$key" "$((16#$field))"
done
case "$key" in
  00000000000000000000000000000001|00000000000000000000ffff7f??????) printf '::1' ;;
  *) printf 'ipv6:%s' "$key" ;;
esac
