#!/usr/bin/env bash
# Invoked under flock by the firewall and NetworkManager dispatcher.
set -euo pipefail
expected=$1
interface=${2:-wlp1s0}
action=${3:-reload}
[[ $interface == wlp1s0 ]] || exit 0
case "$action" in
  up|pre-up|down|pre-down|dhcp4-change|reapply|reload) ;;
  *) exit 0 ;;
esac

# Revoke first, including before activating a new Wi-Fi profile. A firewall
# restart recreates nixos-fw and invokes this script again with action=reload.
rule=(-i wlp1s0 -s 192.168.1.0/24 -p tcp -m multiport --dports 445,8096 -j nixos-fw-accept)
if iptables -w 5 -C nixos-fw "${rule[@]}" 2>/dev/null; then
  iptables -w 5 -D nixos-fw "${rule[@]}"
fi
case "$action" in pre-up|pre-down|down) exit 0 ;; esac

# Dispatcher events may be stale. Always ask NetworkManager for the live
# connection, including on a firewall reload without dispatcher variables.
uuid=$(nmcli -w 3 -g GENERAL.CON-UUID device show wlp1s0) || exit 0
[[ $uuid =~ ^[a-f0-9-]{36}$ ]] || exit 0
digest=$(printf '%s' "$uuid" | sha256sum)
[[ ${digest%% *} == "$expected" ]] || exit 0
auth=$(nmcli -w 3 -g 802-11-wireless-security.key-mgmt connection show uuid "$uuid") || exit 0
case "$auth" in wpa-psk|sae|wpa-eap|wpa-eap-suite-b-192) ;; *) exit 0 ;; esac
iptables -w 5 -I nixos-fw 1 "${rule[@]}"
