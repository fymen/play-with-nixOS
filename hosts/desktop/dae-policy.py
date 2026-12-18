"""Compose the NixOS-owned global and bypass rules with a DaeStudio export."""
import ipaddress
import json
import re
import subprocess
import sys
from pathlib import Path


def compose(draft, template, guards, routes):
    # Only accept the six sections emitted by this pinned DaeStudio. It
    # materializes subscriptions as inline nodes, so file includes aren't needed.
    sections = []
    depth = 0
    for line in draft.splitlines():
        tokens = re.sub(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|#.*""", "", line).strip()
        if not tokens:
            continue
        if "'" in tokens or '"' in tokens or re.search(r"\binclude\b", tokens):
            raise ValueError("unexpected directive or quote")
        if not depth:
            if not re.fullmatch(r"[a-z]+ \{", tokens):
                raise ValueError("unexpected top-level statement")
            sections.append(tokens.split()[0])
        if tokens == "}":
            depth -= 1
        elif re.fullmatch(r"[\w-]+\s*\{", tokens):
            depth += 1
        elif "{" in tokens or "}" in tokens:
            raise ValueError("unexpected inline block")
        elif sections[-1] == "subscription":
            raise ValueError("subscriptions must be resolved by DaeStudio")
    if depth or sections != ["global", "subscription", "node", "dns", "group", "routing"]:
        raise ValueError("unexpected DaeStudio export structure")
    if "file://" in draft or "\x00" in draft or "\r" in draft:
        raise ValueError("invalid reference")
    global_config = template.split("\ndns {", 1)[0]
    body = draft[draft.index("\nsubscription {"):]
    before, routing = body.rsplit("\nrouting {\n", 1)
    for route in routes:
        if route.get("dst", "default") != "default" and route.get("protocol") == "ra":
            network = ipaddress.IPv6Network(route["dst"])
            guards += f'  dip("{network}") -> must_direct\n'
    return global_config + before + "\nrouting {\n" + guards + routing


if __name__ == "__main__":
    template, guards, ip = sys.argv[1:]
    result = subprocess.run([ip, "-j", "-6", "route", "show", "dev", "eno1"],
                            check=True, capture_output=True, timeout=5)
    sys.stdout.write(compose(sys.stdin.read(), Path(template).read_text(),
                             Path(guards).read_text(), json.loads(result.stdout)))
