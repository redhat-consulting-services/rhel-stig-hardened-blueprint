#!/usr/bin/env python3
"""Re-embed the canonical host-setup and host-setup-hint.sh into every blueprint.

Image Builder has no include mechanism, so both scripts live verbatim inside a
`data = '''...'''` block in all three blueprints. Edit the canonical file at the
repo root, then run this to propagate the change.

    python3 tools/embed-host-setup.py            rewrite the blueprints in place
    python3 tools/embed-host-setup.py --check    report drift, change nothing (exit 1 if any)

Takes blueprint paths so it also works on the filled-in copies under build/:

    python3 tools/embed-host-setup.py build/rhel98-stig-prod-*.toml

Idempotent: a second run reports "unchanged".
"""

import argparse
import pathlib
import sys

EMBEDDED = {
    "/usr/local/sbin/host-setup": "host-setup",
    "/etc/profile.d/zz-host-setup-hint.sh": "host-setup-hint.sh",
}

OPEN = "data = '''"
CLOSE = "'''"


def rewrite(blueprint, bodies):
    """Return the blueprint text with every embedded script replaced."""
    lines = blueprint.read_text().splitlines(keepends=True)
    out, i, seen = [], 0, set()
    while i < len(lines):
        out.append(lines[i])
        target = next(
            (p for p in bodies if lines[i].strip() == f'path = "{p}"'), None
        )
        if target:
            while lines[i].rstrip("\n") != OPEN:        # header up to data = '''
                i += 1
                out.append(lines[i])
            i += 1
            while lines[i].rstrip("\n") != CLOSE:       # skip the old body
                i += 1
            out.append(bodies[target])
            out.append(lines[i])
            seen.add(target)
        i += 1

    missing = sorted(set(bodies) - seen)
    if missing:
        sys.exit(f"{blueprint}: no embedded block found for {missing}")
    return "".join(out)


def main():
    root = pathlib.Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("blueprints", nargs="*")
    args = ap.parse_args()
    check = args.check

    bodies = {p: (root / f).read_text() for p, f in EMBEDDED.items()}

    targets = (
        [pathlib.Path(p) for p in args.blueprints]
        if args.blueprints
        else sorted((root / "blueprints").glob("*.toml"))
    )

    drift = False
    for blueprint in targets:
        new = rewrite(blueprint, bodies)
        changed = new != blueprint.read_text()
        drift |= changed
        if changed and not check:
            blueprint.write_text(new)
        print(f"{'DRIFT    ' if check and changed else 'updated  ' if changed else 'unchanged'} {blueprint}")

    if check and drift:
        sys.exit("\nBlueprints are out of sync. Run: python3 tools/embed-host-setup.py")


if __name__ == "__main__":
    main()
