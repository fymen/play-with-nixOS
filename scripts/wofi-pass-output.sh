# Sourced into the patched wofi-pass. Only the explicit auto action may type.
# Match the requested key literally. A regex could copy several unrelated fields.
function pass_field() {
    local line
    _pass show "$1" | {
        IFS= read -r line || return 1
        while IFS= read -r line || [[ -n "$line" ]]; do
            if [[ "$line" == "$2:"* ]]; then
                _trim "${line#*:}"
                cat >/dev/null
                return 0
            fi
        done
        return 1
    }
}

function output_field() {
    local passname="$1" field="$2" username password value status
    [[ -n "$field" ]] || return 1
    if [[ "$field" == auto ]]; then
        [[ "$FLAG_COPY" == 0 ]] || return 1
        username="$(pass_get "$passname" "$PASS_FIELD_USERNAME")" || return 1
        password="$(pass_get "$passname" password)" || return 1
        if [[ -z "$username" || -z "$password" || "$username$password" == *[[:cntrl:]]* ]]; then
            notify-send "wofi-pass" "Auto-fill requires a username and password."
            return 1
        fi
        # Let the compositor restore focus. Stop on a failed username or Tab.
        sleep 0.15
        printf '%s' "$username" | wtype - || return 1
        wtype -P Tab -p Tab || return 1
        printf '%s' "$password" | wtype -
        return
    fi

    # Never use a configurable command or pass the field value in argv.
    value="$(pass_get "$passname" "$field")" || return 1
    [[ -n "$value" ]] || return 1
    # End only this offer. Clearing the clipboard later could erase a newer copy.
    status=0
    printf '%s' "$value" | timeout -k 1 45 wl-copy --foreground --sensitive --type text/plain || status=$?
    if (( status != 0 && status != 124 )); then
        notify-send "wofi-pass" "Copy failed."
        return "$status"
    fi
}
