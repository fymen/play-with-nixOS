"""Keep Doona's config intact except for the Tailscale exit DNS listener."""

import os
from pathlib import Path
import re
import stat
import sys
import tempfile


LISTENER = "tcp+udp://127.0.0.1:53"
# Skip comments and consume quoted strings as single tokens. Leave bare URLs
# intact (including ://), separating the colon only after the bind key.
TOKEN = re.compile(r"""
    (?P<comment> \#[^\n]* | //[^\n]* | /\*.*?\*/ )
  | "(?:[^"\\]|\\.)*" | '(?:[^'\\]|\\.)*' | `[^`]*`
  | (?P<invalid> ["'`] | /\* )
  | (?:dns|bind)(?=[:\s]|/\*) | : | [^\s{}"'`#]+ | [{}]
""", re.VERBOSE | re.DOTALL)


def with_listener(config):
    """Require exactly one top-level dns block and one compatible direct bind."""
    depth = 0
    previous = start = None
    in_dns = bound = False
    tokens = (m for m in TOKEN.finditer(config) if m.lastgroup != "comment")
    for token in tokens:
        word = token[0]
        if token.lastgroup == "invalid":
            raise ValueError("Unterminated string or comment in config.dae")
        if word == "{":
            if depth == 0 and previous == "dns":
                if start is not None:
                    raise ValueError("Duplicate dns block in config.dae")
                in_dns = True
                start = token.end()
            depth += 1
        elif word == "}":
            depth -= 1
            if depth < 0:
                raise ValueError("Unexpected closing brace in config.dae")
            if depth == 0:
                in_dns = False
        elif in_dns and depth == 1 and word == "bind":
            if bound:
                raise ValueError("Duplicate Honk DNS listener")
            key_sep = next(tokens, None)
            value = next(tokens, None)
            if not key_sep or key_sep[0] != ":" or not value:
                raise ValueError("Invalid Honk DNS listener")
            if value[0] not in (LISTENER, f"'{LISTENER}'", f'"{LISTENER}"', f"`{LISTENER}`"):
                raise ValueError("Honk DNS listener conflicts with tailscaled resolver")
            bound = True
        previous = word

    if depth or start is None:
        raise ValueError("Expected balanced braces and one dns block in config.dae")
    if bound:
        return config

    newline = "\r\n" if "\r\n" in config else "\n"
    line_end = re.match(r"[ \t]*(?:#[^\r\n]*)?\r?\n", config[start:])
    if line_end:
        start += line_end.end()
    insert = ("" if line_end else newline) + f"    bind: '{LISTENER}'" + newline
    return config[:start] + insert + config[start:]


def ensure_listener(path):
    original = path.lstat()
    if not stat.S_ISREG(original.st_mode):
        raise ValueError("Expected a regular config.dae file")
    config = path.read_bytes().decode()
    updated = with_listener(config)
    if updated == config:
        return

    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(updated.encode())
        # Avoid replacing a newer version if Doona just saved an edit.
        current = path.lstat()
        if (not os.path.samestat(original, current)
                or original.st_size != current.st_size
                or original.st_mtime_ns != current.st_mtime_ns):
            raise ValueError("Honk config changed during validation")
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        ensure_listener(Path(sys.argv[1]))
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
