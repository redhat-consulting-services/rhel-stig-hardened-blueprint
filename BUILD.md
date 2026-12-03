# Building the RHEL 9.8 DISA STIG Images

This guide is for the **image team**. Consumers deploying the images use [README.md](README.md).

## Repository layout

```
rhel98-stig/
├── BUILD.md                         this file
├── README.md                        consumer guide (ship alongside the images)
├── host-setup                       first-login helper (canonical copy, embedded in all blueprints)
├── host-setup-hint.sh               login hint (canonical copy, embedded in all blueprints)
├── files/
│   ├── etc_issue                    canonical warning banner (embedded in all blueprints)
│   ├── stig-exclusions              canonical STIG exceptions, one rule ID + reason per line
│   ├── stig-exclusions-<image>      per-image overlay: bare ID adds, !ID removes (virtual, desktop)
│   └── stig-variables-<image>       per-image XCCDF variable overrides (virtual, desktop: crypto policy)
├── tools/embed-host-setup.py        host-setup + hint → blueprints
├── tools/embed-banner.py            banner → blueprints; --regex prints the SSG regex
├── tools/make-tailoring.py          exclusions + variables + banner → JSON tailoring → blueprints
├── blueprints/
│   ├── rhel98-stig-virtual.toml   ova / vmdk / qcow2  cloud-init on (vSphere spec, guestinfo, NoCloud), AD + IdM join tools
│   ├── rhel98-stig-baremetal.toml image-installer     cloud-init off, unattended STIG kickstart
│   └── rhel98-stig-desktop.toml   image-installer     GNOME, break-glass user only, no Satellite
├── cloud-init/                      user-data / network-config skeletons + README with examples (VMware and KVM)
└── build/                           your filled-in copies — you create this; never commit it
```

Everything under `files/` and `host-setup` is **canonical**: it exists once and the
tools copy it into every blueprint. Never hand-edit an embedded copy.

The blueprints in the repo are **templates with `CHANGE_ME` placeholders**. Filled-in copies contain password hashes and keys, so keep them in a private repo or vault-backed pipeline, never next to the public templates.

## How the three blueprints differ

`virtual` and `baremetal` are one server family. `virtual` builds both VM formats: the image type, not the blueprint, decides VMware or KVM, and adds the matching guest agent (`open-vm-tools` for `ova`/`vmdk`, `qemu-guest-agent` for `qcow2`). **`desktop` is a separate image** that shares
only the canonical content; see *The desktop image* below.

| | virtual | baremetal | desktop |
|---|---|---|---|
| Image types | `ova`, `vmdk` (VMware), `qcow2` (KVM / OpenShift) | `image-installer` | `image-installer` |
| STIG disk layout (`rootvg`) | `[customizations.disk]` | Kickstart in `[customizations.installer.kickstart]` (the type rejects disk customizations) | Kickstart, desktop sizes |
| cloud-init | Enabled; stock `cloud.cfg`, drop-in `90-rhel98-stig.cfg` also pins `disable_vmware_customization: false` (inert on KVM) | Units masked, `cloud-init.disabled` | `cloud-init.disabled` |
| Accounts | `[[customizations.user]]` | `user` / `sshkey` lines in the kickstart (can't be combined with user customizations) | Kickstart, **`localadmin` only** |
| Extra packages | `cloud-init`; AD join: `realmd`, `adcli`, `sssd`, `oddjob`, `oddjob-mkhomedir`, `samba-common-tools`, `krb5-workstation`; IdM join: `ipa-client` | — (installed when needed) | GNOME + desktop apps |
| Kernel | `net.ifnames=1` (overrides osbuild's `net.ifnames=0`) | — | — |
| Crypto policy | `FIPS:AD-SUPPORT:STIG` | `FIPS:STIG` | `FIPS:AD-SUPPORT:STIG` |
| First boot | VMware: vCenter customization spec or guestinfo user-data; KVM: NoCloud. All via cloud-init, + `host-setup` | `host-setup` | `host-setup` |

Everything else is identical across the two **server** blueprints: the base package set, STIG remediation and tailoring, the accounts themselves, sudoers, `host-setup`, timezone and locale.

### The desktop image

`rhel98-stig-desktop` is ISO-only and does not track the server family. It is versioned independently — don't sync its version with the servers'.

| | |
|---|---|
| Desktop | **GNOME**, not XFCE. XFCE is EPEL-only on RHEL 9, and all 16 of STIG's GUI rules (`dconf_gnome_*`, `gnome_gdm_*`) target GDM and GNOME dconf keys — on GNOME remediation enforces them, under XFCE every one becomes an excluded finding. |
| Accounts | One break-glass `localadmin` in the kickstart. **No `svc-satellite`**, so `sudo_remove_nopasswd` is *not* excluded for this image — the overlay drops it. Everyday users are expected to come from an AD join, day-2. |
| Exclusions | `files/stig-exclusions` **plus** `files/stig-exclusions-desktop`. The overlay drops `sudo_remove_nopasswd` and adds `xwindows_remove_packages` and `xwindows_runlevel_target` — both unavoidable for any graphical image — and `fips_crypto_subpolicy` (see *Crypto policy* below). 6 exclusions vs 5 on virtual and 4 on bare metal. |
| Target | `graphical.target`, set in `%post`, because `xwindows_runlevel_target` is excluded and nothing else sets it. |
| Disk | First fixed block device of **at least 60 GiB**, in `/sys/block` order (`nvme0n1`, `sda`, `sdb`, `vda`). USB-attached disks are skipped so the installer stick can't be wiped. Fails closed with a specific message when nothing qualifies. Override with `desktopdisk=<name>` on the installer kernel line. |
| Layout | Fixed LVs total 50 GiB plus 1 GiB `/boot`; `/home` has `--grow`. Consequence: the VG ends up **full**, so the servers' "~6 GiB spare for `lvextend`" invariant does not hold — growing a filesystem later needs another PV. |
| `usbguard` | STIG selects `service_usbguard_enabled`, whose default implicit policy is *block* — that would kill a USB keyboard plugged in after boot. The blueprint ships `/etc/usbguard/rules.conf` allowing HID and hubs and blocking the rest. Tune per site. |

**Why bare metal defines accounts in the kickstart.** Image Builder renders
`[[customizations.user]]` and `[[customizations.group]]` into the kickstart it
generates, so a blueprint that supplies its own kickstart is rejected:

```
customizations.installer.kickstart.contents cannot be used with customizations.user or customizations.group
```

The STIG partition layout needs a custom kickstart (`image-installer` accepts no disk
customizations), so the accounts move into it. One consequence: Anaconda creates them
*after* the STIG-hardened payload is deployed, so they inherit `PASS_MAX_DAYS` and
`INACTIVE` from the hardened `login.defs` / `default/useradd`. The kickstart `%post`
runs `chage -M -1 -I -1 -E -1 svc-satellite` to undo that — without it, Satellite
remote execution is refused on an expired account even with a valid key. The VM
images don't need it, because Image Builder creates users before the OpenSCAP
remediation stage.

## Prerequisites

The build host is **RHEL 9.8**. Image Builder only builds images of the same major version.

```bash
sudo subscription-manager register        # or local/Satellite repos, see "Disconnected builds"
sudo dnf install -y osbuild-composer composer-cli pykickstart openscap-scanner scap-security-guide python3.11
sudo systemctl enable --now osbuild-composer.socket
sudo usermod -aG weldr $USER              # log out/in; otherwise use sudo for composer-cli
composer-cli compose types                # must list ova, vmdk, qcow2, image-installer
```

`python3.11` is there for `tomllib`, which RHEL 9's default `python3` (3.9) doesn't
have. Only the two snippets that *parse* a blueprint need it — the three `tools/*.py`
scripts are text-based and run on any `python3`, including on your workstation.

Plan for about 20 GB free in `/var/lib/osbuild-composer` per concurrent build.

## 1. Prepare a blueprint for an area or requirement

This happens in two stages, **and the order matters**. The generator tools rewrite
the templates in `blueprints/`, not your copy — so do all the canonical edits first,
then copy. Doing it the other way round gives you a `build/` blueprint with a
placeholder banner and a stale tailoring regex, while the real changes sit in
`blueprints/` where nothing will push them.

**Stage A — canonical content (shared by every area).** Edit the canonical file, run
its tool, never touch an embedded copy:

```bash
$EDITOR files/etc_issue          # warning banner      → tools/embed-banner.py
$EDITOR files/stig-exclusions    # STIG exceptions     → tools/make-tailoring.py
$EDITOR host-setup               # first-login helper  → tools/embed-host-setup.py

python3 tools/embed-host-setup.py
python3 tools/embed-banner.py
python3 tools/make-tailoring.py      # order doesn't matter: both read files/etc_issue
```

These run anywhere — plain `python3`, no RHEL tooling needed.

**Stage B — per-area copy and credentials.** Only now take a copy, and fill in the
three credential fields from the table below:

```bash
mkdir -p build
for p in virtual baremetal desktop; do                   # drop any you aren't building
  cp blueprints/rhel98-stig-$p.toml build/rhel98-stig-prod-$p.toml
done

$EDITOR build/rhel98-stig-prod-virtual.toml              # repeat per blueprint

grep -c CHANGE_ME build/rhel98-stig-prod-virtual.toml    # must print 0 when you're done
grep '^name' build/rhel98-stig-prod-virtual.toml         # must be rhel98-stig-prod-virtual
```

`name` is not a `CHANGE_ME`, so the placeholder count won't catch it if you forget —
and composer keys blueprints by name, so a missed rename surfaces much later as
`compose start` not finding the blueprint.

If you need to change canonical content *after* copying, redo stage A and re-copy —
or point the tools at your copy — all three tools take blueprint paths:

```bash
python3 tools/embed-host-setup.py        build/rhel98-stig-prod-*.toml
python3 tools/embed-banner.py            build/rhel98-stig-prod-*.toml
python3 tools/make-tailoring.py          build/rhel98-stig-prod-*.toml
```

With no paths they act on `blueprints/`. Each also takes `--check`, which exits 1 on
drift — so it's safe to wire into a pre-push hook.

| Field | How to generate it |
|---|---|
| `name` | `rhel98-stig-<area>-<blueprint>` (`virtual`, `baremetal`, `desktop`). Composer keys blueprints by name, so every area/blueprint pair needs a unique name. One `virtual` blueprint per area builds both the OVA and the qcow2. |
| `version` | Bump on every change: patch for small fixes, minor for new features, major for layout or account changes. |
| `localadmin` password | `openssl passwd -6`. Paste the full `$6$…` string. Meet the STIG pwquality policy (14+ characters, mixed classes). |
| `localadmin` key | `ssh-keygen -t rsa -b 3072 -C "localadmin@<area>" -f localadmin_<area>`. The `.pub` goes in the blueprint; the private key goes in the vault. **Not Ed25519** — FIPS 140-3 mode rejects it and `localadmin` would be locked out. RSA-3072+ or ECDSA P-256/384 only. |
| `svc-satellite` key | `curl -s https://<satellite-or-capsule>:9090/ssh/pubkey` |
| Warning banner | Don't edit the blueprint. Edit `files/etc_issue`, then run `python3 tools/embed-banner.py` **and** `python3 tools/make-tailoring.py`. See *Warning banner* below — the text alone is not enough. |
| **baremetal:** target disk | Nothing to fill in — `%pre` detects the Dell BOSS virtual disk at install time, so one ISO covers models with different PCI paths. Only set `TARGET_DISK` in `%pre` if the servers don't boot from BOSS. |

The three credential fields are `password = ` / `key = ` under `[[customizations.user]]`
on **virtual**, and `user --password=` / `sshkey` lines inside the kickstart
on **baremetal**. Same values, different syntax.

Sizes are minimums. `rootvg` is at least 60 GiB and the LVs total 54 GiB, so about 6 GiB stays free for `lvextend -r`. If you change sizes, change them in **both** the `[customizations.disk]` block (virtual, in GiB) and the kickstart `part`/`logvol` lines (baremetal, in MiB).

### Crypto policy

`virtual` and `desktop` run `FIPS:AD-SUPPORT:STIG`; `baremetal` keeps the STIG default, `FIPS:STIG`. `AD-SUPPORT` adds the AES-SHA1 Kerberos enctypes that Active Directory needs. Three STIG rules are involved, and only one setting is ours:

| Rule | What it does | Here |
|---|---|---|
| `configure_crypto_policy` | Remediation runs `update-crypto-policies --set <var_system_crypto_policy>`; the check wants exactly that value | Variable overridden in `files/stig-variables-<image>` |
| `fips_custom_stig_sub_policy` | Writes `STIG.pmod`, then runs `update-crypto-policies --set FIPS:STIG` (**hardcoded**) | Left selected; it must run first |
| `fips_crypto_subpolicy` | Check only. Accepts `FIPS` or `FIPS` plus **one** sub-policy | Excluded in `files/stig-exclusions-<image>`; registered in `exceptions.md` |

**It only works because of rule order.** In the SSG 0.1.81 datastream `fips_custom_stig_sub_policy` comes before `configure_crypto_policy`, and remediation follows document order, so the last `--set` is ours. If a later SSG reorders them, the image ends up on `FIPS:STIG` and `configure_crypto_policy` fails in the tailored scan. The *AD-SUPPORT* verify row catches it. Check the order after any `scap-security-guide` update:

```bash
grep -n -o -E 'content_rule_(fips_custom_stig_sub_policy|configure_crypto_policy)"' \
  /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml | head -2    # fips_custom_… first
```

To change the policy: edit `files/stig-variables-virtual` and `files/stig-variables-desktop`, run `python3 tools/make-tailoring.py`, and update `exceptions.md` and README → *FIPS 140-3*.

### Warning banner

The banner is `files/etc_issue`. It reaches each blueprint in **six** places: `/etc/issue`, `/etc/issue.net`, and four variables inside `/etc/stig-tailoring.json` (`login_banner_{text,contents}` and the `dconf_` pair for the GDM greeter). Across three blueprints that's 18 copies. Two tools split the work, so always run both:

```bash
$EDITOR files/etc_issue                       # approved text, verbatim, with its line breaks
python3 tools/embed-banner.py                 # the six literal copies
python3 tools/make-tailoring.py               # the three regex copies
python3 tools/embed-banner.py --check && python3 tools/make-tailoring.py --check
```

`embed-banner.py --check` alone is **not** a clean bill of health — it only knows about the six literal copies. A green check there with a stale regex is exactly the failure described next.

Every blueprint also ships `/etc/tmpfiles.d/zz-remove-cockpit-issue.conf`, a single `r /etc/issue.d/cockpit.issue` line. Cockpit drops that file in, and agetty appends everything in `/etc/issue.d/` to the banner it prints — so without this the console shows the approved text followed by a Web console URL. Image Builder has no delete-file customization, which is why this is a tmpfiles rule rather than a removal: `r` runs in `sysinit.target`, well before getty, and re-runs every boot, so a later `cockpit-ws` install or update can't quietly put the line back.

**The text alone is not enough, and neither is one variable.** `banner_etc_issue` has two halves and they use *different* XCCDF variables: the OVAL check compares `/etc/issue` against `login_banner_text` (a **regex** — words separated by `[\s\n]+`, metacharacters escaped), while the bash remediation *writes* `/etc/issue` from `login_banner_contents` (plain text, backslash-n for line breaks). Override only the regex and remediation still writes the stock DoD banner over your file, while the check now demands yours — wrong banner and a failed rule. `make-tailoring.py` sets both, plus the `dconf_*` pair for the GDM greeter on the desktop image — four variables, and the two `*_contents` formats are **not** the same (`/etc/issue` takes backslash-n line breaks, the GDM one takes a single space-joined line). The tool also refuses a banner containing `'`, `$`, `` ` `` or `\`: each breaks one of the consumers, and it is far cheaper to rephrase than to debug on a built host.

Overriding a variable is not something `[customizations.openscap.tailoring]` can do — it only selects and unselects rules. The osbuild stage underneath does support variable overrides, but composer never populates them. The only route is `[customizations.openscap.json_tailoring]`, which points at a ComplianceAsCode JSON tailoring file **inside the image**, and the two tailoring styles are mutually exclusive — so the rule exclusions live in that JSON too.

That's all wired up already. The canonical inputs are `files/stig-exclusions` (one rule ID per line, with its reason) and `files/etc_issue`. Regenerate after changing either:

```bash
python3 tools/make-tailoring.py             # into every blueprint
python3 tools/make-tailoring.py --check     # confirms no drift
python3 tools/make-tailoring.py --print     # the JSON, to eyeball
```

It writes `/etc/stig-tailoring.json` into each blueprint and keeps its profile ID in step with the `json_tailoring.profile_id` key. You do not run `autotailor` — the ComplianceAsCode tool that turns a JSON tailoring plus a datastream into an XCCDF tailoring — yourself. The build runs it inside the buildroot.


### VMware and KVM: the cloud-init skeletons

`cloud-init/` is not covered by the blueprint, and the KVM and VMware user-data verify steps boot from it.
Fill it in separately — **five fields** to fill. Note `grep` returns six hits: the
extra one is the "Replace every CHANGE_ME" instruction comment at the top of
`user-data.yaml`, which stays. Unlike the blueprint, this never reaches a clean zero,
so work from the table rather than the count. Two of the five are inside
commented-out blocks — uncomment them if you want them.

```bash
cp -r cloud-init build/cloud-init-prod
grep -rn CHANGE_ME build/cloud-init-prod/
```

| File | What to fill in |
|---|---|
| `user-data.yaml` | `localadmin` SSH public key and password hash (same values as the blueprint), GRUB2 password, Satellite registration URL |
| `network-config.yaml` | Addresses. The key is the guest's interface name (`enp1s0` by default), not a label. On VMware the same block goes under `network:` in the guestinfo metadata (`ens192`); see `cloud-init/README.md` |

Same FIPS rule as the blueprint: the key must not be Ed25519.

## 2. Validate

```bash
BP=build/rhel98-stig-prod-virtual.toml
grep -c CHANGE_ME "$BP"                               # 0, or the count still to fill in
composer-cli blueprints push "$BP"                    # syntax and schema check
composer-cli blueprints depsolve rhel98-stig-prod-virtual
```

For the **baremetal** and **desktop** blueprints, also validate the kickstart. Note
the reassignment — only those two carry a kickstart, and running this against the
virtual one above fails with `KeyError: 'installer'`. Repeat it for each:

```bash
BP=build/rhel98-stig-prod-baremetal.toml     # then again with ...-desktop.toml

python3.11 - "$BP" <<'EOF' > /tmp/ks.cfg
import sys, tomllib
print(tomllib.load(open(sys.argv[1], "rb"))["customizations"]["installer"]["kickstart"]["contents"])
print("liveimg --url=file:///placeholder")   # Image Builder adds the real one
EOF

# The kickstart %include-s a file that %pre generates at install time, so give
# the validator a stub - otherwise it fails on the missing file.
printf 'ignoredisk --only-use=sda\nclearpart --all --initlabel --drives=sda\n' > /tmp/target-disk.ks
ksvalidator -v RHEL9 /tmp/ks.cfg

bash -n <(sed -n '/^%pre/,/^%end/p' /tmp/ks.cfg | sed '1d;$d')   # %pre shell syntax
```

> If a future composer version rejects the `%include` (it is resolved by Anaconda
> at install time, not at build time), pin the disk instead: set `TARGET_DISK` at
> the top of `%pre` and build one ISO per model, as before.

**Check that `host-setup` is the same in every blueprint.** Unlike the rest of step 2,
this runs against `blueprints/` — the canonical set — not your `$BP` copy. That's
deliberate: it's checking the templates are internally consistent before you copy. It's embedded in each one, so when you change the canonical `host-setup`, propagate it into every blueprint's `data = '''…'''` block:

```bash
python3 tools/embed-host-setup.py            # rewrite every blueprint
python3 tools/embed-host-setup.py --check    # report drift only, exit 1 if any
```

To verify by hand instead — note this reads the blueprint, so it needs `python3.11`:

```bash
for bp in blueprints/*.toml; do
  python3.11 -c 'import sys,tomllib;f=[x for x in tomllib.load(open(sys.argv[1],"rb"))["customizations"]["files"] if x["path"]=="/usr/local/sbin/host-setup"][0];sys.stdout.write(f["data"])' "$bp" > /tmp/embedded.$$ || { echo "EXTRACT FAILED  $bp"; continue; }
  diff -q /tmp/embedded.$$ host-setup >/dev/null && echo "OK    $bp" || echo "DIFF  $bp"
done
rm -f /tmp/embedded.$$
```

Written that way on purpose: the obvious `… && echo OK || echo DIFF` one-liner reports
`DIFF` when `python3.11` is simply missing, so a tooling problem looks identical to
real drift.

## 3. Build

```bash
composer-cli compose start rhel98-stig-prod-virtual   ova
composer-cli compose start rhel98-stig-prod-virtual   qcow2
composer-cli compose start rhel98-stig-prod-baremetal image-installer
composer-cli compose start rhel98-stig-prod-desktop   image-installer

composer-cli compose status                 # wait for FINISHED
composer-cli compose image <UUID>           # download into the current directory
composer-cli compose logs <UUID>            # on FAILED: tarball with the osbuild log
composer-cli compose delete <UUID>          # clean up after downloading
```

Rename the download for consumers:

```
rhel98-stig-<area>-<platform>-<version>.<ova|qcow2|iso>
e.g. rhel98-stig-prod-vmware-<version>.ova, rhel98-stig-prod-kvm-<version>.qcow2
```

`<platform>` is `vmware`, `kvm`, `baremetal` or `desktop`: what the consumer runs it on, not the blueprint name. Both VM files come from the one `virtual` blueprint.

## 4. Verify each new build

Do this before publishing. It takes one test deployment per platform. Steps marked **all** apply to every image.

| Check | Command or action | Expect |
|---|---|---|
| **all**: STIG state | `sudo host-setup --status` | `STIG mnt : ok`; `FIPS : enabled`; `AIDE db : present` after finishing |
| **all**: FIPS 140-3 | `fips-mode-setup --check; cat /proc/sys/crypto/fips_enabled; update-crypto-policies --show; grep -o 'fips=1\|boot=UUID=[^ ]*' /proc/cmdline` | `FIPS mode is enabled.`; `1`; `FIPS:AD-SUPPORT:STIG` (bare metal: `FIPS:STIG`); both `fips=1` and `boot=UUID=…`. **A `0` here means `fips = true` is missing from the blueprint — STIG remediation cannot fix it, and the crypto policy showing `FIPS:STIG` is not evidence of FIPS mode** |
| **all**: FIPS rejects Ed25519 | On your **workstation**, not the hardened host: `ssh-keygen -t ed25519 -f /tmp/t -N ""; ssh -i /tmp/t localadmin@<host>` | Login refused — confirms the area key must not be Ed25519. Generating the key on the host itself fails instead, which proves nothing about login |
| **all**: disk layout | `sudo vgs; sudo lvs; swapon --show` | `rootvg` at least 60 GiB; LVs 12/10/10/5/5/4/4 GiB for `/`, `/home`, `/var`, `/var/log`, `/var/log/audit`, `/tmp`, `/var/tmp`; 4 GiB swap; about 6 GiB left unallocated |
| **all**: GRUB password enforced | Set it with `host-setup` option 5 (or cloud-init), reboot, press `e` at the GRUB menu | Prompts for user `root` and the password. `host-setup --status` shows `GRUB pw : set`. `set but NOT enforced` means `grub.cfg` doesn't read `user.cfg`: osbuild's own `grub.cfg` never does, so `host-setup` regenerates it with `grub2-mkconfig`. Test it at the GRUB menu; don't rely on a scan to catch it |
| **all**: Kerberos SSH | `sshd -T \| grep -i gssapiauthentication` | `gssapiauthentication yes` |
| **all**: compliance | `oscap xccdf eval --profile xccdf_org.ssgproject.content_profile_stig --report r.html /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml` | The rules in `exceptions.md` fail, plus a number of rules marked manual/not-checked. Record the pass count from the first good build of a release and compare later builds against that — a sudden drop is the signal, not the absolute number. |
| **all**: banner | `cat /etc/issue; cat /etc/issue.net`; log in on the console and over SSH | Both match `files/etc_issue` exactly. If they show the DoD text instead, remediation overwrote them — the `login_banner_text` override didn't take |
| **all**: cockpit banner | `ls /etc/issue.d/` | No `cockpit.issue`. If it's present, check `systemctl status systemd-tmpfiles-setup` — and look at the console banner, which is where it actually shows up |
| **all**: sudo PATH | `sudo host-setup --status` | Runs. `command not found` means the `/etc/sudoers.d/secure-path` drop-in is missing or sudo skipped it |
| **all**: no failed units | `systemctl --failed` | Empty. `sssd.service` in particular should not appear — it ships disabled because STIG writes a domainless `sssd.conf` |
| **all**: accounts | `id localadmin; id svc-satellite; sudo -l -U svc-satellite` | Both exist; NOPASSWD for svc-satellite |
| **all**: no account expiry | `sudo chage -l svc-satellite` | Password and account expiry: never |
| **all**: localadmin SSH key | `ssh -i localadmin_<area> localadmin@<host>` | Login works |
| **servers**: admin tools | `rpm -q nmap-ncat bash-completion vim-enhanced` | All installed |
| **all**: Satellite | Register, then run a REX job `id; sudo -n true` | Job succeeds |
| **virtual, desktop**: AD-SUPPORT | `ls /etc/crypto-policies/policies/modules/STIG.pmod; cat /etc/crypto-policies/back-ends/krb5.config`; then on a test AD domain `realm join` and `kinit <aduser>` | `STIG.pmod` exists; `permitted_enctypes` includes `aes256-cts-hmac-sha1-96` and `aes128-cts-hmac-sha1-96`; join and `kinit` succeed. Policy `FIPS:STIG` instead means `fips_custom_stig_sub_policy` now runs **after** `configure_crypto_policy` (SSG reordered them) — see *Crypto policy* |
| **all**: tailored scan | `oscap xccdf eval --profile xccdf_org.ssgproject.content_profile_stig_tailored --tailoring-file /oscap_data/tailoring.xml --report t.html /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml` | `configure_crypto_policy` and `fips_custom_stig_sub_policy` **pass**; `fips_crypto_subpolicy` is not evaluated (virtual, desktop) |
| **vmware**: cloud-init engine | `grep -r disable_vmware_customization /etc/cloud/`; `systemctl is-enabled cloud-init` | `false` everywhere; `enabled` |
| **vmware**: wizard | Deploy from the template with a customization spec | Hostname, IP and DNS applied with **no extra reboot**; `toolsDeployPkg.log` in `/var/log/vmware-imc/` reports the spec delegated to cloud-init; `cloud-init status --long` says `done`. **Reboot once more before finishing `host-setup`**: IP and hostname must survive (cloud-init reuses its cached customization) |
| **vmware**: guestinfo user-data | Deploy without a spec; set `guestinfo.userdata`/`metadata` from the `cloud-init/` skeleton (see its README) before power-on | Everything applied; `host-setup --status` shows `cloud-init: disabled`; `vmware-rpctool "info-get guestinfo.userdata"` prints `---` (redacted) |
| **vmware**: no default user | `id cloud-user` | No such user |
| **vmware**: NIC names | `ip -br link`; `grep -o 'net.ifnames=[01]' /proc/cmdline` | First NIC `ens192`, not `eth0`; `net.ifnames=0` then `net.ifnames=1`, in that order. `eth0` means the blueprint's `[customizations.kernel]` append is missing or lost to osbuild's default — the guestinfo `network-config` examples then never activate |
| **virtual**: join tools (both formats) | `rpm -q realmd adcli sssd oddjob oddjob-mkhomedir samba-common-tools krb5-workstation ipa-client` | All installed, on the OVA **and** the qcow2 — STIG remediation runs after package install and could remove one |
| **virtual**: guest agent | VMware: `systemctl is-active vmtoolsd`; KVM: `systemctl is-active qemu-guest-agent` | `active`. Each comes from its image type, not the blueprint |
| **kvm**: cloud-init | Boot with the `cloud-init/` skeleton | Everything applied; `host-setup --status` shows `cloud-init: disabled` |
| **kvm**: no default user | `id cloud-user` | No such user |
| **kvm**: NIC names | `ip -br link`; `grep -o 'net.ifnames=[01]' /proc/cmdline` | First NIC `enp1s0`, not `eth0`; `net.ifnames=0` then `net.ifnames=1`. Same failure as the vmware row |
| **virtual**: kernel args and mounts | `cat /proc/cmdline`; `findmnt -o TARGET,OPTIONS /home /tmp /var /var/tmp /var/log /var/log/audit /dev/shm /boot` | `audit=1 audit_backlog_limit=8192 init_on_free=1 page_poison=1 pti=on vsyscall=none` from STIG remediation, plus `fips=1 boot=UUID=… net.ifnames=1`; mounts `/home` `nodev,nosuid` (`noexec` [excepted](exceptions.md)); `/var` `nodev`; `/var/log`, `/var/log/audit`, `/tmp`, `/var/tmp`, `/dev/shm` `nodev,nosuid,noexec`; `/boot` `nodev,nosuid`. The blueprint sets none of these itself, so a gap here means remediation didn't apply them |
| **baremetal**: layout | `findmnt -o TARGET,SOURCE,OPTIONS /home /tmp /var /var/tmp /var/log /var/log/audit /dev/shm`; `cat /proc/cmdline` | All separate with STIG options; `audit=1 audit_backlog_limit=8192` |
| **desktop**: graphical target | `systemctl get-default`; log in at GDM | `graphical.target`; GNOME session starts |
| **desktop**: GUI hardening | `gsettings get org.gnome.desktop.screensaver lock-enabled`; `gsettings get org.gnome.login-screen banner-message-text`; check the GDM greeter | Lock enabled, banner matches `files/etc_issue`, no user list shown — these come from the 16 `dconf_gnome_*` rules, so a failure here means remediation didn't run |
| **desktop**: no Satellite account | `id svc-satellite` | No such user. `sudo -l -U localadmin` prompts for a password — `sudo_remove_nopasswd` is *enforced* on this image |
| **desktop**: USB input survives | Plug in a USB keyboard/mouse after boot; `usbguard list-devices` | Device allowed. If blocked, `/etc/usbguard/rules.conf` didn't ship |
| **desktop**: disk selection | `cat /root/ks-pre.log` | `target disk: <name> (first fixed disk of at least 60GiB)` — and it's the intended disk, not a second data drive |
| **baremetal**: disk detection | `cat /root/ks-pre.log` | `BOSS virtual disk detected: <name>`, and it's the BOSS device — **check this on each new server model** before trusting the ISO on it |

## 5. Publish

| Image | Where |
|---|---|
| OVA | Import and prepare the vCenter template as described in README → *VMware → Prepare the template*. Never power it on. Store it in the content library. |
| qcow2 | OpenShift: `virtctl image-upload` into `openshift-virtualization-os-images`. libvirt: the image share. |
| ISO | The NFS or CIFS share that iDRAC mounts virtual media from. |

Ship `README.md` with every release, and note the version and changes in your changelog.

## Disconnected builds

Point composer at your local or Satellite repos instead of the CDN:

```bash
sudo mkdir -p /etc/osbuild-composer/repositories
ls /usr/share/osbuild-composer/repositories/ | grep rhel-9    # find the file for 9.8
sudo cp /usr/share/osbuild-composer/repositories/<rhel-9.8 file>.json /etc/osbuild-composer/repositories/
sudo vi /etc/osbuild-composer/repositories/<rhel-9.8 file>.json   # set baseurl for BaseOS/AppStream, rhsm: false
sudo systemctl restart osbuild-composer
```

The file in `/etc/` overrides the one in `/usr/share/`. Keep the same file name.

## Changing things

| Change | Where | Notes |
|---|---|---|
| Disable or enable a STIG rule | `files/stig-exclusions`, then `python3 tools/make-tailoring.py` | Only when a STIG control stops something we need from working, documented in `exceptions.md` in the same change: what breaks, why we need it, why loosening is acceptable. Use the full ID `xccdf_org.ssgproject.content_rule_<name>`, with its reason in a comment above it. Look up names with `oscap xccdf generate guide --profile xccdf_org.ssgproject.content_profile_stig /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml` and grep the output — `oscap info --profile` prints only the profile's description, not its rules. Or read ComplianceAsCode `products/rhel9/profiles/stig.profile`. Document every exception in `exceptions.md`. **There is no `[customizations.openscap.tailoring]` block** — it's mutually exclusive with the `json_tailoring` these images use; adding one makes composer reject the blueprint. |
| Disk layout | `[customizations.disk]` (virtual) **and** kickstart `part`/`logvol` lines (baremetal) | Keep the two in sync. Don't mix `[customizations.disk]` with `[[customizations.filesystem]]`; Image Builder rejects that. |
| `host-setup` | Canonical `./host-setup`, then `python3 tools/embed-host-setup.py` | **Never paste it into a blueprint by hand** — that's how the images diverge. Run `bash -n host-setup && shellcheck host-setup` first; one SC2001 at the `sed 's/^/  /'` in `step_stig` is expected and accepted, so one warning means clean — note shellcheck still exits 1 in that state, so don't gate CI on its exit code alone. |
| Packages | `[[packages]]` | The STIG profile may remove some packages at build time. Check `rpm -q` on the result. |
| Accounts | `[[customizations.user]]` (virtual) **and** the `user` / `sshkey` lines in the baremetal kickstart | Two syntaxes, same two accounts — see *How the three blueprints differ*. The desktop image has only `localadmin`, in its own kickstart. Don't add passwords to `svc-satellite`; it's key-only by design. |
