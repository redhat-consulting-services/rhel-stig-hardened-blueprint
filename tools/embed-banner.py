#!/usr/bin/env python3
"""Copy the warning banner in files/etc_issue into every blueprint, and derive
its SSG regex.

The banner lives in two kinds of place and both have to agree:

  * the text itself, in /etc/issue and /etc/issue.net (this tool embeds it)
  * the `login_banner_text` XCCDF variable, which is a *regex*, not plain text
    (this tool prints it; BUILD.md feeds it to autotailor)

Getting those two out of step is silent: the host boots with the right banner
and the STIG scan still reports banner_etc_issue as a failure. Edit
files/etc_issue, never a blueprint, then run this.

    python3 tools/embed-banner.py            rewrite the blueprints in place
    python3 tools/embed-banner.py --check    report drift, change nothing (exit 1 if any)
    python3 tools/embed-banner.py --regex    print the login_banner_text regex

Takes --banner PATH and blueprint paths so it also works on the filled-in
copies under build/:

    python3 tools/embed-banner.py --banner build/etc_issue-prod build/rhel98-stig-prod-*.toml

Idempotent: a second run reports "unchanged".
"""

import argparse
import pathlib
import sys

EMBEDDED = ("/etc/issue", "/etc/issue.net")

OPEN = "data = '''"
CLOSE = "'''"

# SSG writes login_banner_text as a regex: metacharacters escaped, every run of
# whitespace replaced by [\s\n]+ so line wrapping doesn't matter to the check.
METACHARS = r"\.^$*+?()[]{}|-"


def to_regex(text):
    """Return the login_banner_text regex matching this banner text.

    This feeds the OVAL *check*. The thing that actually writes /etc/issue is
    login_banner_contents - see to_contents(). Setting one without the other is
    how you get the stock DoD banner on disk and a failing banner_etc_issue.
    """
    words = text.split()
    if not words:
        sys.exit("banner is empty")
    escaped = (
        "".join("\\" + c if c in METACHARS else c for c in w) for w in words
    )
    return "^(" + r"[\s\n]+".join(escaped) + ")$"


# Characters that break the consumers of these values. The /etc/issue remediation
# is  echo "$login_banner_contents" ...  so $, backtick and backslash are unsafe
# there; the GDM one interpolates into a single-quoted dconf value, so an
# apostrophe truncates the banner. Cheaper to reject than to debug on a host.
UNSAFE = {"'": "apostrophe (breaks the single-quoted GDM dconf value)",
          "$": "dollar (expanded by the remediation's echo)",
          "`": "backtick (expanded by the remediation's echo)",
          "\\": "backslash (mangled by the remediation's sed)"}


def check_safe(text, where):
    bad = sorted({c for c in text if c in UNSAFE})
    if bad:
        reasons = "; ".join(f"{c!r} = {UNSAFE[c]}" for c in bad)
        sys.exit(f"{where}: remove {reasons}")


def to_contents(text):
    """Return the login_banner_contents value: line breaks as literal backslash-n.

    SSG's remediation is:  echo "$login_banner_contents" | sed 's/\\n/\n/g' > /etc/issue
    so line breaks travel as the two characters backslash-n, not as newlines.
    """
    lines = text.rstrip("\n").split("\n")
    if not any(line.strip() for line in lines):
        sys.exit("banner is empty")
    return "\\n".join(lines)


def to_dconf_contents(text):
    """Return the dconf_login_banner_contents value: ONE line, spaces only.

    Different format from to_contents() on purpose. SSG's dod_default for this
    variable is a single unwrapped line, and the GDM rule drops it straight into
    a single-quoted dconf value with no backslash-n conversion - so emitting the
    /etc/issue form here would put literal \\n in the greeter.
    """
    words = text.split()
    if not words:
        sys.exit("banner is empty")
    return " ".join(words)


def rewrite(blueprint, body):
    """Return the blueprint text with every embedded banner replaced."""
    lines = blueprint.read_text().splitlines(keepends=True)
    out, i, seen = [], 0, set()
    while i < len(lines):
        out.append(lines[i])
        target = next(
            (p for p in EMBEDDED if lines[i].strip() == f'path = "{p}"'), None
        )
        if target:
            while lines[i].rstrip("\n") != OPEN:        # header up to data = '''
                i += 1
                out.append(lines[i])
            i += 1
            while lines[i].rstrip("\n") != CLOSE:       # skip the old body
                i += 1
            out.append(body)
            out.append(lines[i])
            seen.add(target)
        i += 1

    missing = sorted(set(EMBEDDED) - seen)
    if missing:
        sys.exit(f"{blueprint}: no embedded block found for {missing}")
    return "".join(out)


def main():
    root = pathlib.Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--regex", action="store_true")
    ap.add_argument("--contents", action="store_true")
    ap.add_argument("--dconf-contents", action="store_true")
    ap.add_argument("--banner", default=None)
    ap.add_argument("blueprints", nargs="*")
    args = ap.parse_args()

    banner = pathlib.Path(args.banner) if args.banner else root / "files" / "etc_issue"
    body = banner.read_text()
    if CLOSE in body:
        sys.exit(f"{banner}: contains ''' and would end the TOML string")
    if not body.endswith("\n"):
        sys.exit(f"{banner}: must end with a newline")
    check_safe(body, str(banner))

    if args.regex:
        print(to_regex(body))
        return

    if args.contents:
        print(to_contents(body))
        return

    if args.dconf_contents:
        print(to_dconf_contents(body))
        return

    targets = (
        [pathlib.Path(p) for p in args.blueprints]
        if args.blueprints
        else sorted((root / "blueprints").glob("*.toml"))
    )

    drift = False
    for blueprint in targets:
        new = rewrite(blueprint, body)
        changed = new != blueprint.read_text()
        drift |= changed
        if changed and not args.check:
            blueprint.write_text(new)
        state = "DRIFT    " if args.check and changed else "updated  " if changed else "unchanged"
        print(f"{state} {blueprint}")

    if args.check and drift:
        sys.exit("\nBlueprints are out of sync. Run: python3 tools/embed-banner.py")


if __name__ == "__main__":
    main()
