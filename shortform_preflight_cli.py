#!/usr/bin/env python3
"""
Console entry points for Shortform Preflight.

The auditing logic lives in the skill scripts under ``skills/<skill>/scripts/``.
This shim locates those scripts (repository checkout, editable install, or a
working directory that contains the ``skills/`` folder) and runs the requested
tool with the current interpreter, forwarding all command-line arguments.
"""

import subprocess
import sys
import sysconfig
from pathlib import Path

TOOLS = {
    "shortform-preflight": ("shortform-preflight", "run_preflight.py"),
    "shortform-safezone-lint": ("shortform-safezone-lint", "check_safezone.py"),
    "retention-drop-forensics": ("retention-drop-forensics", "audit_retention.py"),
    "caption-readability-lint": ("caption-readability-lint", "lint_captions.py"),
    "seamless-loop-engineer": ("seamless-loop-engineer", "check_loop.py"),
}


def find_script(tool: str) -> Path | None:
    skill, filename = TOOLS[tool]
    rel = Path("skills") / skill / "scripts" / filename
    candidates = [
        Path(__file__).resolve().parent / rel,   # repository checkout / editable install / wheel install (skills/ ships beside this module)
        Path(sysconfig.get_paths()["purelib"]) / rel,  # site-packages of the running interpreter
        Path.cwd() / rel,                        # running from the package root
        Path(__file__).resolve().parent.parent / rel,
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def run(tool: str) -> int:
    script = find_script(tool)
    if script is None:
        print(
            f"Error: could not locate the '{tool}' skill script. "
            "Run this command from the Shortform Preflight package folder "
            "(the directory that contains the `skills/` folder).",
            file=sys.stderr,
        )
        return 2
    proc = subprocess.run([sys.executable, str(script), *sys.argv[1:]])
    return proc.returncode


def main() -> None:
    raise SystemExit(run("shortform-preflight"))


def safezone_main() -> None:
    raise SystemExit(run("shortform-safezone-lint"))


def retention_main() -> None:
    raise SystemExit(run("retention-drop-forensics"))


def captions_main() -> None:
    raise SystemExit(run("caption-readability-lint"))


def loop_main() -> None:
    raise SystemExit(run("seamless-loop-engineer"))


if __name__ == "__main__":
    main()
