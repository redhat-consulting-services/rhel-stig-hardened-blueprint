# cloud-init for rhel98-stig-virtual

**The VMware (OVA) and KVM (qcow2) images, both built from `rhel98-stig-virtual`.** The bare-metal and desktop images have cloud-init disabled.

| File | Pass it as |
|---|---|
| [`user-data.yaml`](user-data.yaml) | KVM: `virt-install --cloud-init user-data=…`. OpenShift: `cloudInitNoCloud.userData`. VMware: `guestinfo.userdata`, see [VMware](#vmware) |
| [`network-config.yaml`](network-config.yaml) | KVM: `virt-install --cloud-init network-config=…`. OpenShift: `cloudInitNoCloud.networkData`. VMware: goes inside `guestinfo.metadata` instead |

Replace every `CHANGE_ME`. Filled-in copies contain hashes and keys: keep them out of public repos. Everything in `user-data.yaml` is optional; delete what you don't need.

## What `user-data.yaml` does

| Block | Effect |
|---|---|
| `hostname`, `fqdn`, `timezone` | Host identity. |
| `users` | Adds SSH keys to `localadmin`, which is already in the image. `lock_passwd: false` is **required**: without it, cloud-init locks localadmin's password. Never list `svc-satellite`. |
| `ssh_pwauth` | `true` allows SSH password login, `false` is keys only. Leave the line out to keep the image setting (password login allowed). |
| `ntp` | chrony servers. |
| `/boot/grub2/user.cfg` | GRUB password (STIG manual item). Hash with `grub2-mkpasswd-pbkdf2`. The image's `grub.cfg` doesn't read this file, so `runcmd` regenerates it with `grub2-mkconfig`; without that, the password is stored but never asked for. |
| `grow-pv` | Grows the LVM PV if the virtual disk was enlarged. LVs are **not** grown: use `lvextend -r` per mount. |
| `runcmd` | Runs at the end of first boot, in order: grow the PV, make GRUB enforce the password, lock cloud-init's network config, disable cloud-init for future boots, rebaseline AIDE (a few minutes), mark the host as set up. |

The last three `runcmd` steps matter. Without the network lock, cloud-init re-renders the network on later boots. NetworkManager keeps what cloud-init wrote, in `/etc/NetworkManager/system-connections/`. If cloud-init fails before the end, it runs again on the next boot. Check with `sudo host-setup --status`, which should show `cloud-init: disabled`.

## Optional user-data snippets

**Per-host `localadmin` password** instead of the image default (hash with `openssl passwd -6`):

```yaml
chpasswd:
  expire: false
  users:
    - {name: localadmin, password: "$6$CHANGE_ME", type: hash}
```

**Satellite registration.** In Satellite, go to Hosts → Register Host and copy the generated command. The URL contains a registration token; don't commit it. Add to `runcmd`, before the lock steps:

```yaml
  - [sh, -c, 'curl -sS --cacert /etc/pki/ca-trust/source/anchors/katello-server-ca.crt "https://satellite.example.com/register?CHANGE_ME" | bash']
```

**Keep cloud-init running** on later boots, e.g. to re-customize by changing the instance-id: remove the `cloud-init.disabled` line from `runcmd`.

**OpenShift `accessCredentials`:** the image creates no `cloud-user`, so keys from hypervisor metadata need an explicit `users:` entry.

## Network examples

**The key is the interface name.** On RHEL, cloud-init writes NetworkManager profiles itself, and it ignores `match: name`, globs included. Without a MAC, the profile's `interface-name` is simply the YAML key. So a key of `eth0`, or a label like `nic0`, on a NIC called `enp1s0` gives a profile that never activates, with no error anywhere. The upstream [v2 reference](https://docs.cloud-init.io/en/latest/reference/network-config-format-v2.html#name-scalar) says globbing works with `networkd` only, not NetworkManager; RHEL uses NetworkManager.

Use the guest's real interface name as the key, with no `match:` block. Names come from the NIC's PCI slot (the images boot with `net.ifnames=1` to make sure of it), so every VM from the same template gets the same ones: check once on a test VM with `ip -br link`, then reuse them. With `virt-install` or OpenShift defaults, the first virtio NIC is normally `enp1s0` and the second `enp2s0`. In OpenShift, the interface `name:` in the VM spec (`nic0`) is a label only; it doesn't reach the guest.

Match by MAC (`match: {macaddress: …}`) only when names aren't predictable. Then the MAC must be fixed in the VM spec, or cloud-init has nothing to match.

Every example below is a complete `network-config.yaml`.

**Static, one NIC** (this is the skeleton):

```yaml
version: 2
ethernets:
  enp1s0:
    addresses: [10.0.0.10/24]
    routes: [{to: default, via: 10.0.0.1}]
    nameservers: {addresses: [10.0.0.2, 10.0.0.3], search: [example.com]}
```

**DHCP:**

```yaml
version: 2
ethernets:
  enp1s0:
    dhcp4: true
```

**Second NIC for storage or backend**, no gateway, no DNS:

```yaml
version: 2
ethernets:
  enp1s0:
    addresses: [10.0.0.10/24]
    routes: [{to: default, via: 10.0.0.1}]
    nameservers: {addresses: [10.0.0.2], search: [example.com]}
  enp2s0:
    addresses: [10.20.0.10/24]
    mtu: 9000
```

**Bond + VLAN** (bare-metal style, rarely needed on VMs):

```yaml
version: 2
ethernets:
  enp1s0: {}
  enp2s0: {}
bonds:
  bond0:
    interfaces: [enp1s0, enp2s0]
    parameters: {mode: 802.3ad, lacp-rate: fast, transmit-hash-policy: layer3+4}
vlans:
  vlan100:
    id: 100
    link: bond0
    addresses: [10.0.0.10/24]
    routes: [{to: default, via: 10.0.0.1}]
    nameservers: {addresses: [10.0.0.2], search: [example.com]}
```

## VMware

The VMware image reads cloud-init data from VM `guestinfo` properties. Set them **before the first power-on**:

| Property | Contents |
|---|---|
| `guestinfo.userdata` | `user-data.yaml`, base64 |
| `guestinfo.userdata.encoding` | `base64` |
| `guestinfo.metadata` | the metadata below, base64 |
| `guestinfo.metadata.encoding` | `base64` |

The network goes inside the metadata, under `network:`, in the same v2 format as the [network examples](#network-examples). There's no separate `network-config`:

```yaml
instance-id: web01                 # unique per VM
local-hostname: web01
cleanup-guestinfo: [userdata]      # wipe user-data from guestinfo after reading it
network:
  version: 2
  ethernets:
    ens192:
      addresses: [10.0.0.10/24]
      routes: [{to: default, via: 10.0.0.1}]
      nameservers: {addresses: [10.0.0.2, 10.0.0.3], search: [example.com]}
```

**Keep `cleanup-guestinfo`.** Any process in the guest can read `guestinfo`, and vCenter shows it in the VM's advanced settings. The user-data holds password hashes and possibly a Satellite token. cloud-init overwrites the listed keys with `---` once it has read them.

The first VMXNET3 NIC is normally `ens192`, the second `ens224`. The same naming rule applies as on KVM: check once with `ip -br link`.

With govc (on Linux; macOS `base64` has no `-w0`):

```bash
govc vm.change -vm web01 \
  -e guestinfo.metadata="$(base64 -w0 metadata.yaml)" -e guestinfo.metadata.encoding=base64 \
  -e guestinfo.userdata="$(base64 -w0 user-data.yaml)" -e guestinfo.userdata.encoding=base64
```

Terraform's vSphere provider takes the same keys in `extra_config`. A vSphere 8 customization spec of type *cloud-init* carries the same user-data and metadata, and the image accepts it too.

**Use either guestinfo or a Linux customization spec on a VM, never both.** cloud-init reads guestinfo first and ignores the spec when guestinfo is present.

## Network didn't come up

```bash
ip -br link                                              # actual NIC names
grep -H -E 'interface-name|mac-address' /etc/NetworkManager/system-connections/*.nmconnection
cloud-init status --long
```

A profile whose `interface-name` isn't one of the names `ip -br link` shows is the problem described above. If `ip -br link` shows `eth0`, the VM is from a 4.0.0 image, which booted with osbuild's `net.ifnames=0`: key by `eth0` there. Fix the key in `network-config`, or on the host: `nmcli con mod <profile> connection.interface-name enp1s0 && nmcli con up <profile>`.
