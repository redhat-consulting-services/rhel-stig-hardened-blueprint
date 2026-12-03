# STIG exceptions

These images apply the DISA STIG profile for RHEL 9
(`xccdf_org.ssgproject.content_profile_stig`) with the rules below removed.
Each removed rule is an **open STIG finding**. A scan with the untailored profile
reports it as failed. Carry each one in the POA&M or get it accepted as a risk.

The rule for an exception: **a STIG control stops something we need from working.**
Each entry says what breaks, why we need it, and why loosening the restriction is
acceptable. Nothing is tailored out for convenience.

| Rule (`xccdf_org.ssgproject.content_rule_…`) | Virtual | Bare metal | Desktop |
|---|---|---|---|
| `sudo_remove_nopasswd` | excepted | excepted | enforced |
| `aide_build_database` | excepted | excepted | excepted |
| `sshd_disable_gssapi_auth` | excepted | excepted | excepted |
| `mount_option_home_noexec` | excepted | excepted | excepted |
| `fips_crypto_subpolicy` | excepted | enforced | excepted |
| `xwindows_remove_packages` | enforced | enforced | excepted |
| `xwindows_runlevel_target` | enforced | enforced | excepted |

"Virtual" is `rhel98-stig-virtual`: the VMware (OVA/VMDK) and KVM (qcow2) images.

One XCCDF variable is also changed from the profile's value:

| Variable (`xccdf_org.ssgproject.content_value_…`) | STIG profile | Virtual | Bare metal | Desktop |
|---|---|---|---|---|
| `var_system_crypto_policy` | `FIPS:STIG` | `FIPS:AD-SUPPORT:STIG` | `FIPS:STIG` | `FIPS:AD-SUPPORT:STIG` |

## Rationale

**`sudo_remove_nopasswd`:** the rule removes `NOPASSWD` from sudoers. The
`svc-satellite` account is key-only. It has no password to give sudo, so Satellite
remote execution can't run commands as root without `NOPASSWD`. The account is
never in `wheel` and can't log in with a password. The desktop has no
`svc-satellite`, so the rule stays enforced there.

**`aide_build_database`:** the rule wants an AIDE database to exist. A database
baked into the image would describe the build host, not the deployed host. Each
host builds its own baseline on first setup (`host-setup` or cloud-init). The rule
fails only until that runs.

**`sshd_disable_gssapi_auth`:** the rule sets `GSSAPIAuthentication no`. Kerberos
SSH login is a requirement for this estate, and it needs GSSAPI. Compensating
controls:

- The FIPS crypto policy limits Kerberos to AES enctypes. RC4 and DES are not
  available, including on the images with `AD-SUPPORT`.
- All other STIG SSH restrictions are still enforced.

**`mount_option_home_noexec`:** the rule mounts `/home` with `noexec`. Satellite
remote execution runs Ansible, which stages and executes its modules in
`/home/svc-satellite/.ansible/tmp`. With `noexec`, every job fails. `/home` keeps
`nodev` and `nosuid`. `/tmp`, `/var/tmp`, `/var/log` and `/dev/shm` keep `noexec`.
The desktop has no `svc-satellite` and inherits this exclusion from the server
list. There, its only effect is that users can run tools from `~/.local/bin`.

**`fips_crypto_subpolicy` and `var_system_crypto_policy` (virtual and desktop):**
needed to join Active Directory.

- **What breaks.** Active Directory's strongest Kerberos enctypes are
  `aes256-cts-hmac-sha1-96` and `aes128-cts-hmac-sha1-96`. The FIPS crypto policy
  allows only the SHA-2 AES enctypes, so `realm join` and AD logins fail.
- **Why we need it.** The VMware, KVM and desktop images join AD (they ship
  `realmd` and `adcli` for it).
- **What we loosen.** The crypto policy is `FIPS:AD-SUPPORT:STIG` instead of
  `FIPS:STIG`. The `AD-SUPPORT` sub-policy adds HMAC-SHA1 for Kerberos only, which
  enables the two AES-SHA1 enctypes. `fips_crypto_subpolicy` accepts `FIPS` plus at
  most one sub-policy and has no remediation, so it fails by design and is tailored
  out. Bare metal has no AD tooling and keeps `FIPS:STIG`.
- **Why that's acceptable.** It is the smallest change that makes AD work:
  - The kernel stays in FIPS 140-3 mode, and every other restriction of the FIPS
    policy and the STIG sub-policy is unchanged, including SSH, TLS and every
    non-Kerberos use of SHA-1.
  - RC4 and DES stay unavailable. They would need `AD-SUPPORT-LEGACY`, which is
    not used.
  - `configure_crypto_policy` stays enforced against the tailored value, so a scan
    still catches any other crypto policy.
  - DISA's check text for RHEL-09-215105 provides for it: "If the AD-SUPPORT
    subpolicy module is included (e.g., "FIPS:AD-SUPPORT"), and Active Directory
    support is not documented as an operational requirement with the information
    system security officer (ISSO), this is a finding." Record the AD requirement
    with the ISSO.

**`xwindows_remove_packages`, `xwindows_runlevel_target` (desktop only):** these
rules remove X11 and force `multi-user.target`. Both prevent a graphical session,
and the desktop image exists to provide one. All 16 GNOME and GDM rules
(`dconf_gnome_*`, `gnome_gdm_*`) stay enforced, and they are what harden the
desktop session.
