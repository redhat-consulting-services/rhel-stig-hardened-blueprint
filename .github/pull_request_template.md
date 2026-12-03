Closes #

## What

## Why

## Images affected

- [ ] virtual (OVA / VMDK / qcow2)
- [ ] baremetal (ISO)
- [ ] desktop (ISO)
- [ ] docs only

## Checklist

- [ ] Branch name and commit messages follow the org contribution guidelines
- [ ] Canonical files edited and regenerated with `tools/`; all three `--check` runs clean
- [ ] `version` bumped (servers together, desktop separately) if the change reaches an image
- [ ] New STIG exclusions or variable overrides documented in `exceptions.md`
- [ ] No credentials committed; `CHANGE_ME` count is still 29

## Testing

<!-- Local checks run, and for image changes: depsolve, ksvalidator, build, deployment, oscap scan. Say what you did not run. -->
