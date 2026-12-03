# CLAUDE.md — maintainer instructions for `rhel98-stig`

Instruction sheet for future updates and fixes to this image repo. Read this before
touching anything here.

## What this repo is

Source for a hardened **RHEL 9.8 DISA STIG (with FIPS 140-3)** base image, built with
**Image Builder / osbuild-composer** from three blueprints: `virtual` (VMware OVA/VMDK
and KVM qcow2 from one blueprint), `baremetal` (installer ISO) and `desktop` (GNOME
installer ISO). It ships no compiled artifacts — it is blueprints, one
shell script, cloud-init skeletons and documentation.

Two audiences, two documents. Keep them separate:

| File | Audience | Rule |
|---|---|---|
| `README.md` | **Consumers** who deploy an image | Ships with every release. No build-host instructions. |
| `BUILD.md` | **Image team** who build images | Build host, composer, verification, publishing. |
| `exceptions.md` | Accreditation / security reviewers | Each tailored-out STIG rule, which images it applies to, and why. Ships with every release. |
| `hardening.md` | image team, ISSO / accreditation | **What every image enforces at day 0.** Must describe the current blueprints — update it in the same change as any hardening, tailoring or account change. References exceptions, never repeats their rationale. **Gitignored** — never pushed. |
| `CLAUDE.md` | me | Not shipped to consumers, but **public in the GitHub repo**. Nothing customer-specific in it; that goes in `CLAUDE.local.md`. |
| `CLAUDE.local.md` | me | **Gitignored.** Customer-specific maintainer notes. Loaded alongside this file. |
| `WORKLOG.md` | me, next session | **Gitignored.** Session handoff: open items first, then what changed and why. Update it when you finish a chunk of work; delete entries once they land in the other docs. |

## Layout

```
rhel98-stig/
├── README.md                         consumer guide
├── BUILD.md                          image-team build guide
├── exceptions.md                     STIG exceptions and rationale, for reviewers
├── LICENSE, NOTICE                   Apache 2.0; NOTICE holds the copyright line
├── hardening.md                      day-0 hardening state per image (gitignored)
├── CLAUDE.md                         this file (public)
├── CLAUDE.local.md                   customer-specific maintainer notes (gitignored)
├── WORKLOG.md                        session handoff: open items, then what changed (gitignored)
├── host-setup                        CANONICAL first-login helper (348 lines, bash)
├── host-setup-hint.sh                CANONICAL login hint (/etc/profile.d/zz-host-setup-hint.sh)
├── files/etc_issue                   CANONICAL warning banner (/etc/issue, /etc/issue.net)
├── tools/embed-host-setup.py         re-embeds both canonical scripts into all blueprints
├── tools/embed-banner.py             re-embeds the banner; --regex derives login_banner_text
├── files/stig-exclusions             CANONICAL STIG exclusions (one rule ID per line)
├── files/stig-exclusions-<image>     per-image overlay (virtual, desktop): !removes from base, bare adds
├── files/stig-variables-<image>      per-image XCCDF variable overrides (virtual, desktop: crypto policy)
├── tools/make-tailoring.py           builds /etc/stig-tailoring.json into all blueprints
├── blueprints/
│   ├── rhel98-stig-virtual.toml    ova / vmdk / qcow2  cloud-init enabled (vSphere spec, guestinfo, NoCloud), AD + IdM join tools
│   ├── rhel98-stig-baremetal.toml  image-installer   cloud-init off, unattended STIG kickstart
│   └── rhel98-stig-desktop.toml    image-installer   GNOME, break-glass user only, no Satellite
└── cloud-init/
    ├── README.md                     what each block does, optional snippets, network examples
    ├── user-data.yaml                VMware (guestinfo) and KVM
    └── network-config.yaml           KVM; on VMware it goes inside guestinfo.metadata (v2)
```

Public GitHub repo, Apache 2.0 licensed (`LICENSE`, copyright line in `NOTICE`). `.gitignore` keeps the private docs out — run
`git status --ignored` before a push if you added a file. There is no CI — every check
below is manual.

## The six duplications (this is where bugs come from)

Nothing in this repo is DRY, because Image Builder has no include mechanism. Six
things exist in more than one place and **must be changed in all of them at once**:

1. **`host-setup`** — canonical at `./host-setup`, embedded verbatim in the
   `data = '''…'''` block of `[[customizations.files]]` `path = "/usr/local/sbin/host-setup"`
   in **every** blueprint. Byte-identical, including the trailing newline.
2. **`host-setup-hint.sh`** — same deal, embedded as
   `/etc/profile.d/zz-host-setup-hint.sh` in every blueprint.
3. **Disk layout (servers only)** — `[customizations.disk]` in **virtual** (GiB), and
   the kickstart `part`/`logvol` lines in **baremetal** (MiB). Two places, two
   syntaxes. **The desktop blueprint is not one of them**: it has its own
   layout on purpose (bigger `/`, `/home --grow`) and must not be dragged into sync.
4. **STIG tailoring exclusions** — canonical at `files/stig-exclusions`, generated into
   the `/etc/stig-tailoring.json` block of every blueprint (virtual and desktop
   additionally apply `files/stig-exclusions-<image>`, and variable overrides from
   `files/stig-variables-<image>`), **and** documented in `exceptions.md`
   (the only place exceptions and their rationale are written down; README, BUILD.md
   and `hardening.md` link to it). There is no
   longer an `unselected` array anywhere; don't reintroduce one, it is mutually
   exclusive with `json_tailoring` and composer will reject the blueprint.
5. **Accounts** — `[[customizations.user]]` in **virtual**, but `user` /
   `sshkey` kickstart lines in **baremetal** (see the trap below). Same two accounts,
   two syntaxes.
6. **Warning banner** — canonical at `files/etc_issue`, embedded as `/etc/issue` and
   `/etc/issue.net` in every blueprint, **and** as **four** variables inside each
   `/etc/stig-tailoring.json`. The four are the trap, and cost a wasted build:

   | Variable | Job | Format |
   |---|---|---|
   | `login_banner_text` | regex the OVAL check compares `/etc/issue` against | `^(word[\s\n]+word…)$` |
   | `login_banner_contents` | plain text the bash remediation **writes** to `/etc/issue` | line breaks as literal backslash-n (remediation `sed`s them to newlines) |
   | `dconf_login_banner_text` | regex the GDM OVAL checks | same as above |
   | `dconf_login_banner_contents` | text the GDM rule puts in the dconf value | **one line, spaces** — *not* the backslash-n form; it is interpolated raw into a single-quoted dconf value |

   The two `*_contents` formats differ. Emitting the `/etc/issue` form for GDM puts
   literal backslash-n in the greeter. Three characters are rejected outright by
   `embed-banner.py` because they break a consumer: `'` truncates the single-quoted
   dconf value, and `$`/`` ` ``/`\` are mangled by the remediation's
   `echo "$var" | sed`.

   Set `*_text` alone and remediation writes the stock DoD banner over yours while
   the check demands yours: wrong banner *and* a failed rule. Never hand-write any of
   them — `tools/make-tailoring.py` derives all four from `files/etc_issue`
   (`embed-banner.py --regex` and `--contents` print them individually).

Use `tools/embed-host-setup.py` for 1 and 2, `tools/embed-banner.py` for 6, and
`tools/make-tailoring.py` for 4 (and for 6's regex half — run it after any banner
change, or the tailoring still expects the old wording). Do 3 and 5 by hand, then
re-read every blueprint to confirm.

Timezone and keyboard are a seventh, smaller case: `[customizations.timezone]` /
`[customizations.locale]` in all three blueprints, the kickstart's own `timezone` / `keyboard`
lines in baremetal **and desktop**, `timezone:` in `cloud-init/user-data.yaml`, and the vSphere
customization-spec row in the README. Currently `UTC` and `us` (neutral defaults; set your region in every place above).

## The desktop image is deliberately different

`rhel98-stig-desktop` is **not** a fourth member of the server family. It shares the
canonical content (`host-setup`, banner, sudoers, cockpit tmpfiles, FIPS) and nothing
else. Versioned independently — don't "sync" its version with the servers'.

| Shared with the servers | Desktop-specific |
|---|---|
| `host-setup` + hint, banner, `/etc/stig-tailoring.json`, `secure-path`, cockpit tmpfiles, `fips = true` | Disk layout (50 GiB of LVs, `/home --grow`), GNOME payload, `graphical.target`, no `svc-satellite`, `usbguard` policy, first-disk-over-60GiB `%pre` |

Three things to respect:

- **GNOME, not XFCE.** XFCE is EPEL-only on RHEL 9, and all 16 of STIG's GUI rules
  (`dconf_gnome_*`, `gnome_gdm_*`) target GDM and GNOME dconf keys. On GNOME they are
  enforced by remediation; under XFCE every one becomes an excluded finding with a
  hand-rolled replacement no benchmark validates. This was decided, not defaulted —
  see `hardening.md`.
- **Its exclusions come from an overlay.** `files/stig-exclusions-desktop` drops
  `sudo_remove_nopasswd` (no `svc-satellite`) and adds the two X11 rules and
  `fips_crypto_subpolicy` (crypto policy, see below). `!rule`
  removes from the base list, a bare rule adds. Never add the `dconf_gnome_*` rules
  to it — they are the GUI hardening.
- **The VG ends up full**, because `/home` has `--grow`. The servers' "leave ~6 GiB
  for `lvextend`" invariant does not apply here; growing a filesystem later means
  adding a PV.

## osbuild stage order (verified, and load-bearing)

From `pkg/manifest/os.go` in osbuild/images: FIPS stages are added at line ~1019,
then the OpenSCAP autotailor + remediation stages, with the comment *"We need to run
the OpenSCAP stages as the last stage before SELinux"*, then the SELinux relabel.

So **OpenSCAP remediation runs after everything else we write.** Two consequences
worth remembering before changing anything:

- osbuild's FIPS stage sets the crypto policy to plain `FIPS`. Remediation then runs
  two rules that each call `update-crypto-policies --set`, in datastream order
  (checked in SSG 0.1.81's `ssg-rhel9-ds.xml`): first `fips_custom_stig_sub_policy`,
  which writes `STIG.pmod` and **hardcodes** `--set FIPS:STIG`, then
  `configure_crypto_policy`, which sets `var_system_crypto_policy`. Baremetal keeps
  the profile's `fips_stig` → `FIPS:STIG`. Virtual and desktop override it to
  `FIPS:AD-SUPPORT:STIG` (`files/stig-variables-<image>`), and that only sticks
  because `configure_crypto_policy` runs **second**. If SSG ever reorders them, those
  images silently land on `FIPS:STIG` and `configure_crypto_policy` fails the tailored
  scan. If osbuild's FIPS stage ever moved after OpenSCAP, every image would end up
  on plain `FIPS`. BUILD.md → *Crypto policy* has the one-line order check.
- Remediation also runs *after* `[[customizations.files]]`. That is exactly why the
  banner is done by overriding `login_banner_text` in the tailoring rather than by
  dropping `/etc/issue` alone — a plain file drop would be overwritten by the
  remediation that follows it.

## Hard rules

- **Keep `sssd` in `[customizations.services] disabled`.** `sssd-common` arrives as a
  dependency and its preset enables `sssd.service`, but the STIG profile's five
  `sssd_*` rules write an `/etc/sssd/sssd.conf` with no `[domain/...]` section, so it
  exits 4 on every boot ("No domain is enabled" — systemd mislabels code 4 as
  `NOPERMISSION`, which sends people hunting for a permissions bug that isn't there).
  There is no `service_sssd_enabled` rule, so disabling costs no compliance. Disable,
  **never mask**: `realm join` has to be able to enable it.

- **Never hand-edit the embedded `host-setup` inside a blueprint.** Edit `./host-setup`,
  then run `python3 tools/embed-host-setup.py`. Hand-editing one copy is how the
  images silently diverge. Same for the banner and `tools/embed-banner.py`.
- **Keep `/etc/sudoers.d/secure-path`.** RHEL's stock `secure_path` omits
  `/usr/local/*`, so without that drop-in `sudo host-setup` fails with `command not
  found` — which is what the login hint and the whole README tell people to run.
  The filename must stay dot-free; sudo silently skips `sudoers.d` files containing
  a `.`.
- **Bump `version`** on any change that reaches an image. The two server
  blueprints (`virtual`, `baremetal`) move together; `rhel98-stig-desktop` has its own line and must not be
  synced to theirs. Composer keys blueprints by `name`; a stale version means a
  push that looks like a no-op. Patch = fix, minor = feature, major = disk layout,
  account change or blueprint rename/merge (5.0.0 merged vmware + kvm into virtual).
- **Nothing customer-identifying in a tracked file.** The repo is public. Customer
  names, local paths, and anything from the customer's baseline go in the gitignored
  files only. Check with `git grep` before every push.
- **`CHANGE_ME` placeholders stay.** These templates are public-safe. Filled-in copies
  (password hashes, SSH keys, Satellite REX keys, registration tokens) belong in a
  private repo or vault, never here. There are currently **29** `CHANGE_ME` markers
  across blueprints, cloud-init and `files/etc_issue` — if that count drops,
  something real got committed. Most are the banner placeholder: it lands six times
  per blueprint (`/etc/issue`, `/etc/issue.net`, and the four banner variables in
  `/etc/stig-tailoring.json`), so filling in `files/etc_issue` and rerunning both
  tools drops the count by 19 at once. Credentials are the ones that matter:
  3 per server blueprint, 2 on desktop, 2 in `cloud-init/`.
- **Keep `[customizations.kernel] append = "net.ifnames=1"` in virtual.**
  osbuild's `vmdk`/`ova` and `qcow2` image types hardcode `net.ifnames=0`
  (`data/distrodefs/rhel-9/imagetypes.yaml` in osbuild/images), so without it NICs
  come up as `eth0`, `eth1`… in probe order. Blueprint `append` is added after the
  image type's options (`kernelOptions()` in `pkg/distro/defs/images.go`) and systemd
  takes the last value (`cmdline_get_key()`, systemd v252), so the override wins.
  Every network example in the docs keys by predictable names (`ens192`, `enp1s0`);
  lose this line and they silently never activate. 4.0.0 shipped without it — that's
  how this was found. `image-installer` doesn't set `net.ifnames=0`, so baremetal and
  desktop don't need it.
- **The `virtual` blueprint must stay hypervisor-neutral.** It builds `ova`, `vmdk`
  and `qcow2`. Never list or enable `open-vm-tools`/`vmtoolsd` or
  `qemu-guest-agent` in it: each image type adds its own agent, and enabling a unit
  the other format doesn't have fails that build. Anything hypervisor-specific must
  be inert on the other one, like `disable_vmware_customization` in the cloud-init
  drop-in.
- **`AD-SUPPORT` is a registered STIG exception, needed to join AD.** Virtual and
  desktop run `FIPS:AD-SUPPORT:STIG` (AES-SHA1 Kerberos enctypes). That makes
  `fips_crypto_subpolicy` fail by design (its OVAL accepts `FIPS` plus one
  sub-policy only), so it's excluded in both overlays. Never use
  `AD-SUPPORT-LEGACY`: it adds RC4.
- **Never give `svc-satellite` a password or `wheel` membership.** It is key-only by
  design, and that design is why `sudo_remove_nopasswd` is tailored out.
- **Every new tailoring exclusion or variable override must be documented** in
  `exceptions.md` with a reason, in the same change. `hardening.md` only marks the
  affected setting "excepted" and links there — don't copy the rationale into it. An undocumented exclusion looks like a scan
  failure to the consumer.
- **Don't mix `[customizations.disk]` with `[[customizations.filesystem]]`** — Image
  Builder rejects it. And `image-installer` accepts neither; bare metal partitions
  only via kickstart.
- **Never add `[[customizations.user]]` or `[[customizations.group]]` to the
  baremetal or desktop blueprints.** Image Builder renders those into the kickstart it generates,
  so they're rejected outright alongside custom `kickstart.contents`:
  *"customizations.installer.kickstart.contents cannot be used with
  customizations.user or customizations.group"*. Bare-metal accounts live in the
  kickstart's Accounts block. Files, packages, services and OpenSCAP are fine —
  those go into the OS payload, not the kickstart.
- **Nothing inside a `'''…'''` TOML block may contain three single quotes**, not even
  in a comment. It silently ends the string and the parse error surfaces far below.
  Run the TOML parse check after every kickstart or `host-setup` edit.
- **Keep `GSSAPIAuthentication` on.** Kerberos SSH login depends on it; that's a
  deliberate, documented exception, and under STIG it is an *open finding* rather
  than a tailoring nicety. The README has a "Kerberos and GSSAPI" section with the
  compensating controls — keep it in step with the tailoring comment.
- **FIPS comes from `fips = true` in `[customizations]`, nothing else.** The RHEL 9
  STIG profile does **not** contain `enable_fips_mode`; it has
  `sysctl_crypto_fips_enabled`, which is an OVAL check with *no remediation* — it can
  detect FIPS but never enable it. SSG is explicit that enabling FIPS on an installed
  system is "a permanent finding". Remove `fips = true` and the image builds clean,
  scans mostly clean, and silently is not FIPS. Confirmed the hard way on 2026-10-21:
  `/proc/sys/crypto/fips_enabled` was `0` on a fully STIG-remediated image.
  The crypto policy (`FIPS:STIG`, or `FIPS:AD-SUPPORT:STIG` on virtual and desktop)
  is a *separate* thing and is not evidence of FIPS mode.
  FIPS 140-3 is the point of this image.
  If someone asks for Ed25519 keys, the answer is no: FIPS mode rejects them and
  `localadmin` is locked out of every host. RSA-3072+ or ECDSA P-256/384 only, in the
  blueprints, `cloud-init/user-data.yaml` and the BUILD.md keygen row alike.

## What I can verify on this machine, and what I can't

This is macOS. There is no `composer-cli`, no `oscap`, no `ksvalidator`, no RHEL.
**I can never confirm an image builds or passes a STIG scan from here** — say so
rather than implying a change is verified.

All three tools share one interface: no args = act on `blueprints/`, blueprint paths
= act on those instead, `--check` = report drift and exit 1. Keep it that way; the
odd one out is how BUILD.md ends up documenting a flag that silently no-ops.

Runnable here:

```bash
# 1. host-setup syntax + lint
bash -n host-setup && shellcheck host-setup
#    Known/accepted: SC2001 at the `sed 's/^/  /'` in step_stig. One warning = clean.

# 2. all embedded copies byte-match the canonical files
python3 tools/embed-host-setup.py --check
python3 tools/embed-banner.py --check
python3 tools/make-tailoring.py --check

# 3. TOML parses, and no placeholder was accidentally filled in
python3 -I -c 'import tomllib,glob;[tomllib.load(open(f,"rb")) for f in glob.glob("blueprints/*.toml")];print("toml ok")'
grep -rho CHANGE_ME blueprints/*.toml cloud-init/*.yaml files/etc_issue | wc -l    # 29

# 4. YAML skeletons parse  (needs PyYAML, not installed by default on this machine)
python3 -c 'import yaml,glob;[yaml.safe_load(open(f)) for f in glob.glob("cloud-init/*.yaml")];print("yaml ok")'

# 5. versions are in step
grep -n '^version' blueprints/*.toml
```

Needs the RHEL 9.8 build host (`BUILD.md` has the commands) — flag these as
**unverified** in any report:

- `composer-cli blueprints push` / `depsolve` (schema + package resolution)
- `ksvalidator -v RHEL9` on the bare-metal kickstart
- the actual build, the test deployment, and the `oscap` scan

## Workflow by change type

### Changing `host-setup`

1. Edit `./host-setup` only.
2. `bash -n host-setup && shellcheck host-setup`
3. `python3 tools/embed-host-setup.py`
4. Bump `version` (both servers together; desktop separately if affected).
5. If a menu item, flag or `--status` field changed, update **README** → *First login*
   table and the `host-setup` menu listing, and **BUILD.md** → verify table if the
   expected output changed.

Things to respect in that script: it runs on a STIG-hardened host with `noexec` on
`/tmp`, it must stay re-runnable, `set -uo pipefail` (not `-e`) is deliberate so a
failed step doesn't abort the menu, and every step must be skippable. `stig_check`
is called from `show_status`, so it must stay fast and silent on success.

### Changing the warning banner

1. Edit `files/etc_issue` only. It is the literal file contents — it has no comment syntax,
   so anything left in it is shown at login.
2. `python3 tools/embed-banner.py`
3. Bump `version` (both servers together; desktop separately if affected).
4. `python3 tools/make-tailoring.py` — regenerates the `login_banner_text` regex in
   the embedded tailoring. Skipping this is the failure mode worth remembering: the
   banner looks right on the host and `banner_etc_issue` fails anyway, because the
   variable still holds a regex built from the old wording.

The regex convention is SSG's: words joined by `[\s\n]+`, regex metacharacters
escaped, anchored at both ends. That's why line wrapping in `files/etc_issue` doesn't
affect the check, but wording does.

What's printed at the console is `/etc/issue` **plus everything in `/etc/issue.d/`** —
agetty concatenates them. That's why the blueprints ship a tmpfiles rule removing
`/etc/issue.d/cockpit.issue`. Don't replace it with an empty file: the requirement is
that the file is gone, and an empty one is still there for a scanner to find. Anything
else that starts dropping files into `/etc/issue.d/` needs the same treatment, and
won't show up in a `/etc/issue` diff.

### Changing the disk layout

Change both **server** places (see duplication #3) and keep them consistent.
The desktop layout is independent — changing it means editing only its own kickstart
and the table in **README** → *Desktop (ISO)*. Server invariants
documented to consumers: `rootvg` ≥ 60 GiB, LVs total 54 GiB, ~6 GiB left free for
`lvextend -r`, 4 GiB swap, `/boot` 1 GiB plain. If any of those change, update the
table in **README** → *What you get*, the kickstart comment, and **BUILD.md** →
*Prepare a blueprint* and the verify table.

### Adding or removing a STIG exception

The rule: **if a STIG control stops something we need from working, we loosen it and
document what breaks, why we need it, and why loosening the restriction is
acceptable** — in `exceptions.md`, in the same change. Nothing is excepted for
convenience, and the smallest loosening that works wins (e.g. `AD-SUPPORT`, never
`AD-SUPPORT-LEGACY`). Consumers are told the same in README → *Need an exception?*.

Edit `files/stig-exclusions` — one full rule ID per line
(`xccdf_org.ssgproject.content_rule_<name>`), with its reason in a comment above —
then run `python3 tools/make-tailoring.py`, update `exceptions.md`, and mark the setting
"excepted" in `hardening.md` §2 if it appears there.

Why it isn't a blueprint key any more: composer's `[customizations.openscap.tailoring]`
can only select/unselect, with no way to override an XCCDF variable, and the custom
banner needs exactly that. The only mechanism that does both is `json_tailoring`,
which is mutually exclusive with `tailoring`, so the exclusions had to move into the
JSON alongside the `login_banner_text` override. The osbuild stage does accept
`overrides`, but composer never populates it — don't go looking for a blueprint key
that exposes it.

Rule names come from a RHEL host:

```bash
oscap xccdf generate guide --profile xccdf_org.ssgproject.content_profile_stig \
  /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml \
  | grep -o 'xccdf_org\.ssgproject\.content_rule_[A-Za-z0-9_.-]*' | sort -u
```

**Not `oscap info --profile`** — that prints the profile's title and description and
no rules at all, which looks like a working lookup and silently isn't. Alternatively
read ComplianceAsCode `products/rhel9/profiles/stig.profile`. Don't invent rule IDs
from memory, they're easy to get subtly wrong. `hardening.md` §1 has the same
on-host command.

### Changing accounts

Edit `[[customizations.user]]` in virtual **and** the `user` / `sshkey` lines
in the baremetal kickstart. Remember the asymmetry: on the VM images Image Builder
creates users *before* the OpenSCAP remediation stage, so they keep the permissive
`login.defs` defaults; on bare metal Anaconda creates them *after* the hardened
payload is deployed, so they inherit `PASS_MAX_DAYS 365` and the `INACTIVE` default.
That's why the kickstart `%post` has `chage -M -1 -I -1 -E -1 svc-satellite`. Any new
no-password service account needs the same treatment, or Satellite REX breaks on it
~a year in with a confusing "Permission denied (publickey)".

### Touching the bare-metal target disk

The kickstart doesn't name a disk. A `%pre` script matches `BOSS` in the vendor+model
string of each non-removable block device and writes `ignoredisk` / `clearpart` into
`/tmp/target-disk.ks`, which `%include` pulls in — Anaconda's standard dynamic
partitioning pattern, and the reason one ISO covers models with different PCI paths.

Two rules when changing it:

- **Fail closed.** Zero or several matches must stop the install, never fall back to
  "the first disk". It wipes whatever it picks. The current code writes a
  deliberately-unmatchable name so Anaconda halts.
- **The `%include` target doesn't exist at build time.** `ksvalidator` needs a stub
  (BUILD.md step 2 creates one). If composer ever rejects it, the fallback is to set
  `TARGET_DISK` in `%pre` and go back to one ISO per model.

Model strings worth knowing: BOSS-S1/S2 are SATA and report vendor `DELL` + model
`BOSS VD`; BOSS-N1 is NVMe and reports `DELLBOSS N1`. A BOSS card in non-RAID mode
exposes the raw M.2 drives instead, which won't match — that's a config problem on
the server, and stopping is the right answer.

Running shellcheck over the `%pre` body reports SC2013 on the `/proc/cmdline` loop
and SC2086 on `set -- $found`. Both rely on word splitting on purpose; "fixing"
them breaks the cmdline parse and the candidate count. Leave them.

### Adding a package

`[[packages]]` with `version = "*"`. Decide deliberately whether it belongs in
virtual, baremetal or both: the AD join set (`realmd`, `adcli`, `sssd`, `oddjob`,
`oddjob-mkhomedir`, `samba-common-tools`, `krb5-workstation`) and `ipa-client` are
virtual-only (both sets ship on every VM since 5.0.0, so one image serves either
directory), and baremetal has no identity packages on purpose (the user decided
they get installed per host as needed). `cloud-init` is virtual-only. A package
added to virtual lands in the OVA **and** the qcow2, so it must make sense on both. The STIG profile removes some packages at build time, so the result needs
`rpm -q` on a real build.

### Touching cloud-init

The **virtual** images (OVA and qcow2) run cloud-init; baremetal masks the units and drops
`cloud-init.disabled`, desktop drops `cloud-init.disabled`.

On VMware, cloud-init *is* the guest customization engine (since 4.0.0; Perl before).
open-vm-tools hands a customization spec to cloud-init whenever it finds
`disable_vmware_customization: false`. It reads `cloud.cfg.d/*.cfg`, then `cloud.cfg`;
the old belief that it reads only `cloud.cfg` is wrong (checked in
`linuxDeploymentUtilities.c`, 2026-11-18). Stock RHEL `cloud.cfg` already says
`false` (the `is_rhel` block of upstream `cloud.cfg.tmpl`). The drop-in pins it
anyway; the key is inert on KVM. Rules:

- **Never replace `/etc/cloud/cloud.cfg`** with a file customization. It holds the
  module lists; a stub leaves cloud-init doing nothing. Use `cloud.cfg.d`.
- There is one `90-rhel98-stig.cfg` drop-in, in virtual (until 5.0.0 there were two,
  one per hypervisor blueprint).
- `DataSourceVMware` reads envvar, then guestinfo, then IMC (the spec), so guestinfo
  wins over a spec. For IMC, `check_if_fallback_is_allowed()` reuses the cached
  datasource on later boots; that is what keeps the spec's static IP after a reboot.
- Any process in the guest can read guestinfo. The docs tell people to set
  `cleanup-guestinfo: [userdata]` in the metadata; keep that in examples.

Test deployment checks: `grep -r disable_vmware_customization /etc/cloud/` → `false`,
`systemctl is-enabled cloud-init` → `enabled`, and a spec deploy that survives a reboot.

In `cloud-init/user-data.yaml`, the two load-bearing subtleties are `lock_passwd: false`
on `localadmin` (cloud-init locks listed users' passwords otherwise) and `users: []` in the
image drop-in (so no `cloud-user` is created) — don't "simplify" either away.

## Doc drift checklist

These facts are stated in more than one document. When one changes, grep for the others:

| Fact | Lives in |
|---|---|
| Disk layout / sizes | README table, both `[customizations.disk]` blocks, kickstart, BUILD.md |
| STIG exceptions | `files/stig-exclusions` + `-virtual`/`-desktop` overlays, 3× embedded `/etc/stig-tailoring.json`, `exceptions.md` (rationale); "excepted" markers in `hardening.md` |
| Day-0 state (FIPS, mount options, accounts, services, packages, kernel args) | blueprints/kickstarts, `hardening.md` §2, README *What you get*, BUILD.md verify table |
| Crypto policy (`FIPS:AD-SUPPORT:STIG` / `FIPS:STIG`) | `files/stig-variables-virtual` and `-desktop`, `fips_crypto_subpolicy` in both exclusion overlays, `exceptions.md`, `hardening.md` §2/§5, README *What you get* + *Kerberos and GSSAPI* + *FIPS 140-3*, BUILD.md blueprint table, *Crypto policy* and verify rows |
| `host-setup` menu items | script, README first-login table |
| Warning banner | `files/etc_issue`, 6× embedded block, `login_banner_text` in 3× `/etc/stig-tailoring.json`, BUILD.md *Warning banner* + verify row |
| Account names / privileges | `[[customizations.user]]` in virtual + baremetal and desktop kickstarts (incl. baremetal `%post` `restorecon /home/…`), `host-setup` `${SUDO_USER:-localadmin}`, `cloud-init/user-data.yaml` + its README, sudoers file block, README, BUILD.md keygen + verify rows |
| cloud-init drop-in | `90-rhel98-stig.cfg` in virtual |
| NIC names (`ens192`, `enp1s0`) | `net.ifnames=1` append in virtual, `cloud-init/network-config.yaml` + its README, README cloud-init and KVM/OpenShift examples, BUILD.md verify rows |
| Timezone / keyboard | 3× `[customizations.timezone]`/`[customizations.locale]`, baremetal kickstart, cloud-init user-data, README spec table |
| Image/blueprint names | blueprint `name`, README intro table, BUILD.md build commands |
| Version | 2× server blueprint `version` (+ desktop's own), filename convention in BUILD.md |

## Tone for the docs

Both documents are written tight: short declarative sentences, tables over prose,
every command copy-pasteable, gotchas called out where the reader hits them rather
than in a trailing "notes" dump. Match that. Don't add preamble, don't add emoji
(the one ⚠️ on the disk-wipe warning is deliberate), don't pad tables with a column
that says "yes" three times.
