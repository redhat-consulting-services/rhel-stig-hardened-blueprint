#!/usr/bin/env python3
"""Build the JSON tailoring and embed it into every blueprint.

Why this exists, since it isn't obvious from the blueprints alone:

`[customizations.openscap.tailoring]` can only select and unselect rules.
osbuild-composer has no way to override an XCCDF *variable* through it — the
osbuild stage supports `overrides`, but composer never populates it. The only
route to a custom `login_banner_text` is `[customizations.openscap.json_tailoring]`,
which points at a ComplianceAsCode JSON tailoring file **inside the image tree**
(the stage reads it as `{tree}/{filepath}`) and feeds it to `autotailor
--json-tailoring`. The two tailoring styles are mutually exclusive, so the rule
exclusions have to live in that JSON too.

So: files/stig-exclusions + files/etc_issue are canonical, this generates the
JSON, and the JSON is embedded in every blueprint.

Per-image overlays: a blueprint named rhel98-stig-<suffix>.toml also picks up
files/stig-exclusions-<suffix> if it exists. In an overlay, a bare rule ID adds to
the base list and a leading "!" removes one from it — the same convention
ComplianceAsCode uses in its profiles. The desktop image uses this: it has no
svc-satellite, so it drops that exclusion, and it adds the two X11 rules.

Variable overrides work the same way: files/stig-variables (optional, all images)
then files/stig-variables-<suffix> (per image; a key here replaces the base value).
One "<full xccdf value id> = <value>" per line. The four banner variables are
derived from files/etc_issue and may not be set there. The virtual and desktop
images use this for var_system_crypto_policy = FIPS:AD-SUPPORT:STIG.

    python3 tools/make-tailoring.py            rewrite the blueprints in place
    python3 tools/make-tailoring.py --check    report drift, change nothing (exit 1 if any)
    python3 tools/make-tailoring.py --print    print the JSON, change nothing

Idempotent: a second run reports "unchanged".
"""

import argparse
import importlib.util
import json
import pathlib
import sys

EMBEDDED = "/etc/stig-tailoring.json"

BASE_PROFILE = "xccdf_org.ssgproject.content_profile_stig"
TAILORED_PROFILE = "xccdf_org.ssgproject.content_profile_stig_tailored"
# Four variables, two jobs. *_text is the regex the OVAL check compares against;
# *_contents is the plain text (backslash-n for line breaks) that the bash
# remediation actually writes. Set only the first and remediation happily writes
# the stock DoD banner over yours while the check demands yours - which is
# exactly the bug this file had until 2026-10-21.
# The dconf_* pair is the GDM greeter banner: inert on the server images, where
# the dconf rules aren't selected, and load-bearing on the desktop image.
V = "xccdf_org.ssgproject.content_value_"
BANNER_TEXT_VARS = [V + "login_banner_text", V + "dconf_login_banner_text"]
BANNER_CONTENTS_VAR = V + "login_banner_contents"        # backslash-n line breaks
BANNER_DCONF_CONTENTS_VAR = V + "dconf_login_banner_contents"   # ONE line, spaces

OPEN = "data = '''"
CLOSE = "'''"


def load_banner_mod(root):
    """Load embed-banner so both tools derive values the same way."""
    sys.dont_write_bytecode = True      # don't litter tools/ with __pycache__
    spec = importlib.util.spec_from_file_location(
        "embed_banner", root / "tools" / "embed-banner.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_exclusions(path):
    rules = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            rules.append(line)
    if not rules:
        sys.exit(f"{path}: no rule IDs found")
    return rules


def apply_overlay(base, overlay_path):
    """Return base with the overlay's additions and !removals applied."""
    rules = list(base)
    for item in read_exclusions(overlay_path):
        if item.startswith("!"):
            drop = item[1:]
            if drop not in rules:
                sys.exit(f"{overlay_path}: '!{drop}' is not in the base list")
            rules.remove(drop)
        elif item not in rules:
            rules.append(item)
    return rules


def read_variables(path):
    """Parse '<value id> = <value>' lines into a dict (missing file = empty)."""
    out = {}
    if not path or not path.is_file():
        return out
    for n, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not key.startswith(V) or not value:
            sys.exit(f"{path}:{n}: expected '{V}<name> = <value>'")
        if key in BANNER_TEXT_VARS + [BANNER_CONTENTS_VAR, BANNER_DCONF_CONTENTS_VAR]:
            sys.exit(f"{path}:{n}: {key} is derived from files/etc_issue, don't set it here")
        out[key] = value
    return out


def build(root, banner_path, exclusions_path, overlay_path=None,
          variables_path=None, var_overlay_path=None):
    mod = load_banner_mod(root)
    text = banner_path.read_text()
    mod.check_safe(text, str(banner_path))
    regex = mod.to_regex(text)
    contents = mod.to_contents(text)
    dconf_contents = mod.to_dconf_contents(text)
    rules = read_exclusions(exclusions_path)
    if overlay_path and overlay_path.is_file():
        rules = apply_overlay(rules, overlay_path)
    variables = {**read_variables(variables_path), **read_variables(var_overlay_path)}
    doc = {
        "profiles": [
            {
                # must match json_tailoring.profile_id in the blueprints, which the
                # stage passes as --new-profile-id
                "id": TAILORED_PROFILE,
                "base_profile_id": BASE_PROFILE,
                "title": "DISA STIG for RHEL 9 with documented exceptions",
                "rules": {r: {"evaluate": False} for r in rules},
                "variables": {
                    **{v: {"value": regex} for v in BANNER_TEXT_VARS},
                    BANNER_CONTENTS_VAR: {"value": contents},
                    BANNER_DCONF_CONTENTS_VAR: {"value": dconf_contents},
                    **{k: {"value": v} for k, v in sorted(variables.items())},
                },
            }
        ]
    }
    return json.dumps(doc, indent=2) + "\n"


def rewrite(blueprint, body):
    """Return the blueprint text with the embedded tailoring JSON replaced."""
    lines = blueprint.read_text().splitlines(keepends=True)
    out, i, seen = [], 0, False
    while i < len(lines):
        out.append(lines[i])
        if lines[i].strip() == f'path = "{EMBEDDED}"':
            while lines[i].rstrip("\n") != OPEN:         # header up to data = '''
                i += 1
                out.append(lines[i])
            i += 1
            while lines[i].rstrip("\n") != CLOSE:        # skip the old body
                i += 1
            out.append(body)
            out.append(lines[i])
            seen = True
        i += 1

    if not seen:
        sys.exit(f"{blueprint}: no embedded block found for {EMBEDDED}")
    return "".join(out)


def main():
    root = pathlib.Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--print", dest="show", action="store_true")
    ap.add_argument("--banner", default=None)
    ap.add_argument("--exclusions", default=None)
    ap.add_argument("blueprints", nargs="*")
    args = ap.parse_args()

    banner = pathlib.Path(args.banner) if args.banner else root / "files" / "etc_issue"
    exclusions = (
        pathlib.Path(args.exclusions)
        if args.exclusions
        else root / "files" / "stig-exclusions"
    )
    targets = (
        [pathlib.Path(p) for p in args.blueprints]
        if args.blueprints
        else sorted((root / "blueprints").glob("*.toml"))
    )

    def body_for(blueprint):
        suffix = blueprint.stem.replace("rhel98-stig-", "", 1)
        overlay = root / "files" / f"stig-exclusions-{suffix}"
        var_overlay = root / "files" / f"stig-variables-{suffix}"
        body = build(root, banner, exclusions, overlay,
                     root / "files" / "stig-variables", var_overlay)
        if CLOSE in body:
            sys.exit("generated JSON contains ''' and would end the TOML string")
        return body

    if args.show:
        for blueprint in targets:
            sys.stdout.write(f"=== {blueprint.name} ===\n")
            sys.stdout.write(body_for(blueprint))
        return

    drift = False
    for blueprint in targets:
        new = rewrite(blueprint, body_for(blueprint))
        changed = new != blueprint.read_text()
        drift |= changed
        if changed and not args.check:
            blueprint.write_text(new)
        state = "DRIFT    " if args.check and changed else "updated  " if changed else "unchanged"
        print(f"{state} {blueprint}")

    if args.check and drift:
        sys.exit("\nBlueprints are out of sync. Run: python3 tools/make-tailoring.py")


if __name__ == "__main__":
    main()
