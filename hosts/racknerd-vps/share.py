"""Compatibility entry point for the original RackNerd export command."""
import argparse
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--identity", type=Path, default=Path.home() / ".ssh/id_ed25519")
    args = parser.parse_args()
    script = Path(__file__).resolve().parents[2] / "scripts/relay_users.py"
    os.environ.update(RELAY_IDENTITY=str(args.identity), RELAY_CLIENT="all",
                      RELAY_NAME="", RELAY_OUTPUT=str(args.output))
    os.execv(sys.executable, [sys.executable, "-I", str(script), "racknerd-vps", "export"])
