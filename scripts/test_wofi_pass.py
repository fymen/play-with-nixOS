"""Exercise the actual output policy without a display, pass store or clipboard."""
import os
from pathlib import Path
import subprocess
import unittest


SCRIPT = Path(__file__).with_name("wofi-pass-output.sh")
MOCKS = r"""
set -euo pipefail
source "$1"
FLAG_COPY=$2
PASS_FIELD_USERNAME=login
pass_get() {
    case "$2" in
        login) printf '%s' 'demo user' ;;
        password) printf '%s' 'fake pass' ;;
        empty) return 0 ;;
        failed) printf 'partial'; return 1 ;;
        *) printf '%s' "$2" ;;
    esac
}
sleep() { :; }
notify-send() { :; }
wtype() {
    if [[ "$*" == '-' ]]; then
        printf 'type=%s\n' "$(cat)"
    else
        printf 'key=%s\n' "$*"
        return "$result"
    fi
}
timeout() {
    printf 'copy=%s:%s\n' "$*" "$(cat)"
    return "$result"
}
result=$4
output_field demo "$3"
"""


class WofiPassTests(unittest.TestCase):
    def dispatch(self, field, result=0, copy_only=False):
        p = subprocess.run(["bash", "-c", MOCKS, "test", SCRIPT, str(int(copy_only)), field, str(result)],
                           env={"PATH": os.environ["PATH"]}, text=True, capture_output=True, timeout=5)
        self.assertEqual(p.stderr, "")
        return p.returncode, p.stdout

    def test_only_auto_types(self):
        self.assertEqual(self.dispatch("auto"), (0, "type=demo user\nkey=-P Tab -p Tab\ntype=fake pass\n"))
        self.assertEqual(self.dispatch("auto", copy_only=True), (1, ""))
        self.assertEqual(self.dispatch("auto", 1), (1, "type=demo user\nkey=-P Tab -p Tab\n"))

    def test_all_other_fields_use_sensitive_stdin(self):
        for field, value in (("login", "demo user"), ("password", "fake pass"), ("autotype", "autotype"),
                             ("<<--OTP-->>", "<<--OTP-->>"), ("notes", "notes")):
            with self.subTest(field=field):
                self.assertEqual(self.dispatch(field),
                                 (0, f"copy=-k 1 45 wl-copy --foreground --sensitive --type text/plain:{value}\n"))

    def test_no_output_on_cancel_or_failed_lookup(self):
        for field in ("", "empty", "failed"):
            self.assertEqual(self.dispatch(field), (1, ""))

    def test_expiry_and_copy_failure_never_type_or_clear(self):
        for code in (124, 7):
            status, output = self.dispatch("password", code)
            self.assertEqual(status, 0 if code == 124 else code)
            self.assertEqual(output.count("copy="), 1)
            self.assertNotIn("type=", output)
            self.assertNotIn("--clear", output)
