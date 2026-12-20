"""Install Honk policy fragments without importing private state into Nix."""

import hashlib
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile


BIND = "    bind: 'tcp+udp://127.0.0.1:53'"
LISTENER = "dns {\n" + BIND + "\n}"
FILES = ("dns.dae", "routing.dae")
DOMAINS = re.compile(r"(?:qname|domain)\((full:[\w.-]+(?:, full:[\w.-]+)*)\) -> ")
INCLUDE = re.compile(
    r"(?m)^include \{\n    (nix-rules-[a-f0-9]{16})/dns\.dae\n    \1/routing\.dae\n\}$"
)


def read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular Honk file")
    return path.read_bytes().decode()


def block(text, name):
    # Only migrate the known top-level layout. Never guess at private sections.
    matches = re.findall(r"(?ms)^" + name + r" \{\n.*?^\}$", text)
    if len(matches) != 1:
        raise ValueError(f"Expected one top-level {name} block")
    return matches[0]


def policy_lines(text):
    return [s.strip() for s in text.splitlines() if s.strip() and not s.lstrip().startswith("#")]


def generation(parts):
    return "nix-rules-" + hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def plan(root, original, templates):
    current = INCLUDE.search(original)
    if current:
        directory = root / current[1]
        if directory.is_symlink() or block(original, "dns") != LISTENER or re.search(
            r"(?m)^routing\s*\{", original
        ):
            raise ValueError("Unexpected managed configuration layout")
        previous = [read(directory / name) for name in FILES]
        if generation(previous) != current[1]:
            raise ValueError("Managed rules changed outside Nix; inspect before switching")
    else:
        dns = block(original, "dns")
        routing = block(original, "routing")
        previous = [dns.replace(BIND + "\n", "", 1), routing]

    # These two host lists are local subscription data, never Nix inputs.
    rendered = []
    for before, template in zip(previous, templates, strict=True):
        domains = DOMAINS.findall(before)
        if len(domains) != 1 or template.count("@nodeDomains@") != 1:
            raise ValueError("Cannot identify the node-domain exception")
        rendered.append(template.replace("@nodeDomains@", domains[0]))

    folder = generation(rendered)
    include = f"include {{\n    {folder}/dns.dae\n    {folder}/routing.dae\n}}"
    if current:
        result = original[:current.start()] + include + original[current.end():]
    else:
        if any(policy_lines(a) != policy_lines(b) for a, b in zip(previous, rendered)):
            raise ValueError("Live policy differs from initial migration; refusing to overwrite")
        if dns.count(BIND) != 1:
            raise ValueError("Unexpected DNS listener")
        # Honk merges the entry's sections before *all* included sources.
        # Put the former inline rules first, ahead of existing private includes.
        result = include + "\n" + original.replace(dns, LISTENER, 1).replace(routing, "", 1)
    return result, folder, rendered


def validate(honk, path):
    # beta.7 lacks a check subcommand. delay validates the whole file before
    # looking up a node. An absent random name stops it before any connection.
    missing = "validate-" + secrets.token_hex(16)
    result = subprocess.run(
        [honk, "--config", path, "delay", missing],
        capture_output=True, timeout=25,
    )
    expected = f"Node '{missing}' not found in configuration".encode()
    if result.returncode != 1 or expected not in result.stderr:
        raise ValueError("Honk rejected the staged configuration")


def install(root, templates, honk, check_only=False):
    path = root / "config.dae"
    original = read(path)
    updated, folder, rendered = plan(root, original, templates)
    directory = root / folder
    if directory.exists():
        if directory.is_symlink() or [read(directory / n) for n in FILES] != rendered:
            raise ValueError("Managed rule files have been edited outside Nix")
        if updated == original:
            return
    # Relative includes (including private groups) resolve from the entry's
    # parent. A non-.dae candidate is invisible to Honk's include globs.
    with tempfile.TemporaryDirectory(dir=root, prefix="nix-stage-") as tmp:
        stage = Path(tmp)
        for name, text in zip(FILES, rendered):
            (stage / name).write_text(text)
        with tempfile.NamedTemporaryFile(dir=root, suffix=".candidate") as probe:
            preview = INCLUDE.sub(lambda m: m[0].replace(folder, stage.name), updated, count=1)
            probe.write(preview.encode())
            probe.flush()
            validate(honk, Path(probe.name))
        if read(path) != original:
            raise ValueError("Doona saved changes during validation")
        if check_only:
            return
        # Publish both includes before the entry file can reference either.
        if not directory.exists():
            stage.rename(directory)
    with tempfile.NamedTemporaryFile(dir=root, suffix=".candidate", delete_on_close=False) as f:
        f.write(updated.encode())
        f.close()
        validate(honk, Path(f.name))
        if not INCLUDE.search(original):
            backup = root / "config.before-nix-rules.bak"
            if not backup.exists():
                with backup.open("x") as copy:
                    copy.write(original)
            elif read(backup) != original:
                raise ValueError("Previous backup differs from the private configuration")
        if read(path) != original:
            raise ValueError("Doona saved changes during migration")
        os.replace(f.name, path)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[5:] not in ([], ["--check"]):
            raise ValueError("Unexpected arguments")
        install(Path(sys.argv[1]), [read(Path(p)) for p in sys.argv[3:5]], sys.argv[2],
                check_only=bool(sys.argv[5:]))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"Honk policy installation failed: {exc}") from None
