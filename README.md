# RHEL 9.8 DISA STIG Base Image

A generic, hardened RHEL 9.8 base built from the `rhel98-stig` blueprint. The DISA STIG for Red Hat Enterprise Linux 9 is applied when the image is built, so a deployed host starts out hardened and only needs its identity: hostname, network, DNS, NTP and a GRUB password.

**These images run in FIPS 140-3 mode.** That is part of the STIG profile, and it constrains your SSH keys: Ed25519 does not work. See [FIPS 140-3](#fips-140-3).

| Image | Blueprint | Use it for | First-boot configuration | Section |
|---|---|---|---|---|
| `*.ova` / `*.vmdk` | `rhel98-stig-virtual` | VMware vCenter / VCF / ESXi | vSphere customization spec or guestinfo user-data (both via cloud-init) + `host-setup` | [VMware (OVA)](#vmware-ova) |
| `*.qcow2` | `rhel98-stig-virtual` | RHEL KVM (libvirt) and OpenShift Virtualization | cloud-init, or `host-setup` | [KVM (qcow2)](#kvm-qcow2) |
| `*.iso` | `rhel98-stig-baremetal` | Bare metal servers (Dell PowerEdge, iDRAC) | Unattended install (STIG layout from the ISO's kickstart) + `host-setup` | [Bare metal (ISO)](#bare-metal-iso) |
| `*.iso` | `rhel98-stig-desktop` | **Workstations** — GNOME desktop | Unattended install + `host-setup` | [Desktop (ISO)](#desktop-iso) |

The first three are one **server** family: same hardening, same accounts, same `host-setup`, same partition layout (built into the VM images, created by the ISO's kickstart on bare metal). Only first-boot configuration differs. The OVA and the qcow2 are built from the same blueprint, so their contents are identical apart from the guest agent (`open-vm-tools` or `qemu-guest-agent`). **cloud-init is enabled in the VMware and KVM images**; bare metal has it disabled at build time.

**The desktop image is a different thing.** Same hardening baseline and the same `host-setup`, but a GNOME graphical session, a bigger `/home`, no Satellite service account, and only a break-glass `localadmin`. Everything below applies to it *except* where a section says otherwise — read [Desktop (ISO)](#desktop-iso) first if that's the image you have.

Images are built **per area** (for example `rhel98-stig-prod`), and each area has its own SSH keys. Use the image for the area the host belongs to. The area and version are in the file name. Include both when you report an issue.

---

## What you get

- RHEL 9.8, minimal install, with SELinux enforcing, firewalld (SSH only), auditd and chronyd enabled.
- DISA STIG hardening, including password and lockout policy, SSH restrictions, audit rules, kernel module blacklists, AIDE and a restrictive umask (077).
- **FIPS 140-3 mode**, enabled at build time: the kernel boots with `fips=1` and the system-wide crypto policy is `FIPS:AD-SUPPORT:STIG` (VMware, KVM and desktop) or `FIPS:STIG` (bare metal). Only FIPS-approved algorithms are available to SSH, TLS and Kerberos. See [FIPS 140-3](#fips-140-3).
- A volume group `rootvg` (at least 60 GiB), with a separate logical volume for each STIG mount:

  | Mount | LV | Size | Options |
  |---|---|---|---|
  | `/` | `rootlv` | 12 GiB | |
  | `/home` | `homelv` | 10 GiB | nodev, nosuid |
  | `/var` | `varlv` | 10 GiB | nodev, nosuid |
  | `/var/log` | `varloglv` | 5 GiB | nodev, nosuid, noexec |
  | `/var/log/audit` | `auditlv` | 5 GiB | nodev, nosuid, noexec |
  | `/tmp` | `tmplv` | 4 GiB | nodev, nosuid, noexec |
  | `/var/tmp` | `vartmplv` | 4 GiB | nodev, nosuid, noexec |
  | swap | `swaplv` | 4 GiB | |

  The LVs total 54 GiB, and the rest of `rootvg` stays free for growing them (see [Growing disks](#growing-disks)). `/boot` (1 GiB) and `/boot/efi` are plain partitions. **The desktop image uses a different layout** — see [Desktop (ISO)](#desktop-iso).

- A local user named `localadmin` (member of `wheel`) with:
  - an **area-specific SSH key**. The private key is held by the team that owns the area, so get access from them.
  - a **console password**, handed out separately by the image team. Every host starts with the same password, so `host-setup` asks you to change it.

  **root login is not available.**
- **Server images only:** a service account named `svc-satellite` for day-2 configuration through Red Hat Satellite (remote execution and Ansible). It has SSH key login only, no password, and passwordless sudo. See [Day-2 management with Satellite](#day-2-management-with-satellite). The desktop image has no such account.
- `host-setup`, a first-login helper that sets the host's identity.
- **VMware and KVM images:** `cloud-init`, so a host can be fully configured without logging in. Skeletons are in [`cloud-init/`](cloud-init/); see [Configuring with cloud-init](#configuring-with-cloud-init).
- **Server images:** `nc` (`nmap-ncat`), `vim` and `bash-completion` on top of the minimal install.
- **Directory join tooling, ready for day-2:**

  | Image | Packages | Join with |
  |---|---|---|
  | VMware and KVM | `realmd`, `adcli`, `sssd`, `oddjob`, `oddjob-mkhomedir`, `samba-common-tools`, `krb5-workstation`, `ipa-client` | `realm join` (Active Directory) or `ipa-client-install` (IdM) |
  | Bare metal | none; install what the host needs | — |

  `sssd` ships disabled until the join enables it.
- Images before 4.0.0 (desktop 2.0.0) named the local account `admin`. It was renamed because IdM has a built-in `admin`. Existing hosts keep the old name.
- From 5.0.0 the VMware and KVM images come from one blueprint, `rhel98-stig-virtual`, and both carry the AD and the IdM tooling. Before that, VMware had only the AD set and KVM only `ipa-client`.
- NICs have predictable names: `ens192` for the first VMXNET3 NIC, `enp1s0` for the first virtio NIC. The 4.0.0 VMware and KVM images named them `eth0`, `eth1`… by mistake; 4.0.1 fixes that. Existing 4.0.0 hosts keep `eth0`.

## Minimum resources

| | Minimum | Recommended |
|---|---|---|
| vCPU | 2 | 2+ |
| RAM | 2 GiB | 4 GiB+ |
| Disk | 62 GiB (the image size) | Larger is fine: grow the PV and the extra space lands in `rootvg` |
| Firmware | UEFI or BIOS | UEFI |

---

## First login (all image types)

On an unconfigured host, every login shows this:

```
  This host has not been set up yet.
  Run:  sudo host-setup
```

Log in as `localadmin` **on the console** with the initial password, not over SSH. A network change can drop an SSH session. Once the network is up, use SSH with the area key for everything else.

```
sudo host-setup
```

The current state is shown at the top of the menu. Every step is optional, so do only the steps you need:

| # | Step | Notes |
|---|---|---|
| 1 | Hostname | Use the FQDN. Press Enter to keep the current one. |
| 2 | Network | Choose a NIC by number, name or altname, then pick static, DHCP or off. Leave the gateway empty on storage and backend NICs. Repeat for each NIC. |
| 3 | DNS | Set per interface. Usually set on the NIC that has the default gateway. |
| 4 | NTP | Replaces the default pool with your site's NTP servers. |
| 5 | GRUB password | Required by STIG. Set it on every host. |
| 6 | nmtui | For bonds, VLANs, bridges and teams. |
| 7 | List interfaces | Shows name, altnames, MAC, link state, driver and IP. |
| 8 | Rebaseline AIDE | Offered automatically on exit if you changed anything. |
| 9 | STIG mount/boot check | Checks the separate STIG mounts, their mount options, `/dev/shm` and the audit kernel arguments, and fixes what it can. All images should already show `ok`. Use it to verify a new build or fix drift. |
| q | Finish | Locks cloud-init (VMware and KVM images, see below), builds the first AIDE database (it isn't in the image) or offers a rebaseline, offers an `localadmin` password change, then marks the host as set up. |

If VMware customization or cloud-init has already configured the host, the status header tells you so. In that case, check the values, set the GRUB password, and finish. If nothing is needed at all, run:

```
sudo host-setup --skip       # mark as set up, change nothing
sudo host-setup --status     # show current state only
```

**VMware and KVM images: finishing locks cloud-init.** (On the bare-metal image, cloud-init is already disabled at build time.) cloud-init re-applies its network config on later boots until it's told not to, so it would overwrite settings made with `host-setup` or nmtui. Both `q` and `--skip` therefore:
- write `/etc/cloud/cloud.cfg.d/99-host-setup-network-lock.cfg` (`network: config: disabled`). Changing the network in `host-setup` also writes this immediately.
- create `/etc/cloud/cloud-init.disabled`, so cloud-init doesn't run on future boots.

NetworkManager keeps whatever config is current. **Always finish (or `--skip`) before the first reboot.** The status header shows the cloud-init state.

**Change the `localadmin` password before the host goes into service.** `--skip` doesn't prompt for it, so run `sudo passwd localadmin` yourself in that case.

> STIG lockout applies to SSH, the console and `sudo`: **three** wrong passwords within 15 minutes lock the account **until someone resets it**. There is no timed unlock. A locked account also refuses SSH keys. `localadmin` is the only interactive account and root is locked, so if `localadmin` is locked, nobody can reach the host to run `faillock --reset`. Don't share `localadmin` between people, and log in with your key, not a password.

---

## Configuring with cloud-init

**VMware and KVM images.** Instead of running `host-setup` by hand, you can configure everything at first boot. The skeletons, what each block does, optional snippets and network examples are in [`cloud-init/`](cloud-init/README.md). On VMware the data goes into `guestinfo` properties; see [cloud-init → VMware](cloud-init/README.md#vmware).

**Name each NIC by its real interface name** (e.g. `enp1s0`) as the key in `network-config`. On RHEL, cloud-init ignores `match: name`, so a key like `eth0` silently leaves the network down. (On a 4.0.0 VMware or KVM image the NIC really is `eth0`; check with `ip -br link`.)

## VMware (OVA)

Built from `rhel98-stig-virtual.toml` as image type `ova`. **cloud-init does the guest customization.** `open-vm-tools` hands the customization spec over to cloud-init. VMware's Perl engine is not used, and `perl` is no longer included. The same cloud-init also accepts user-data through `guestinfo`; see [User-data (optional)](#4-user-data-optional).

The OVA from Image Builder has **no network adapter**, and its VM settings are minimal. Prepare it **once**, when you create the template, not every time someone deploys from it. Customization specs configure NICs by their order, so a template without a NIC can't be customized. Leaving it to each deployer also means they may pick the wrong adapter type.

### 1. Prepare the template (once per image version)

1. In vCenter, go to **Deploy OVF Template**, select the `.ova`, and name the VM `rhel98-stig-<area>-<version>`. **Do not power it on.**
2. **Edit Settings → Virtual Hardware:**
   - **Add New Device → Network Adapter.** Use type **VMXNET3**, select any port group (deployers change it later), and tick **Connect At Power On**.
   - **Hard disk:** leave it at the image size (about 62 GiB), or enlarge it if you want more free space in `rootvg`.
   - **CPU / Memory:** 2 vCPU / 4 GiB.
3. **Edit Settings → VM Options:**
   - **Guest OS:** Linux, *Red Hat Enterprise Linux 9 (64-bit)*. Guest customization depends on this being correct.
   - **Boot Options → Firmware:** EFI.
4. Optional: **Actions → Compatibility → Upgrade VM Compatibility** to your cluster's level.
5. **Actions → Template → Convert to Template.** If you use a content library, use **Clone to Template in Library** instead.

If the VM was powered on by mistake, reset it before converting it, so clones don't share identity:

```bash
sudo rm -f /etc/host-setup.done /etc/cloud/cloud-init.disabled /etc/cloud/cloud.cfg.d/99-host-setup-network-lock.cfg
sudo cloud-init clean --logs
sudo truncate -s 0 /etc/machine-id
sudo poweroff
```

### 2. Create a customization spec (once per network or area)

Go to **Policies and Profiles → VM Customization Specifications → New**:

| Page | Setting |
|---|---|
| Name and target OS | Target guest OS: **Linux** |
| Computer name | **Use the virtual machine name**, or *Enter a name in the Clone/Deploy wizard*. Domain name: `example.com` |
| Time zone | UTC (set your own), hardware clock **UTC** |
| Customization script | Leave empty |
| Network | **Manually select custom settings.** On NIC1, set IPv4 to **Prompt the user for an IPv4 address when the specification is used**, then enter the subnet mask and gateway. Add NIC2 and later NICs (no gateway) if the template has them. |
| DNS settings | DNS servers and search domains |

Because of the **Prompt** setting, one spec serves every VM on that network. Each deployer types in only the IP.

### 3. Deploy a VM from the template (the wizard)

1. Right-click the template → **New VM from This Template**.
2. Choose the name, folder, compute resource and storage.
3. **Select clone options:** tick **Customize the operating system**, **Customize this virtual machine's hardware** and **Power on virtual machine after creation**.
4. **Customize guest OS:** pick the spec, then type the VM's IP address when prompted.
5. **Customize hardware:** set **Network adapter 1** to the correct port group, and resize the disk if needed. If you add NICs here, the spec must have the same number of NICs.
6. Finish. On first boot, cloud-init applies the spec (hostname, IP, gateway, DNS, timezone). There is no extra reboot.
7. Open the **web console** and run `sudo host-setup`. Check the values in the status header, set **NTP** (option 4) and the **GRUB password** (option 5), change the `localadmin` password, and finish.

The spec form doesn't cover NTP, the GRUB password or the `localadmin` password, which is why step 7 is still needed. All later configuration goes through Satellite.

**Standalone ESXi** has no templates or customization specs. Deploy the OVA for each VM, add the NIC as in step 1, power on, and run `host-setup` on the console. Without a spec or user-data, cloud-init brings NIC1 up on DHCP. `host-setup` changes that and locks it as usual.

### 4. User-data (optional)

To configure the whole host without logging in (NTP, GRUB password, Satellite registration), give the VM cloud-init user-data instead of a customization spec. Two ways:

- **`guestinfo` properties**, set before first power-on with govc, PowerCLI or Terraform `extra_config`. The steps and a metadata example with the network are in [cloud-init → VMware](cloud-init/README.md#vmware).
- A **vSphere 8 customization spec of type *cloud-init***, which carries the same user-data and metadata.

**Use a Linux customization spec or `guestinfo` on a VM, never both.** cloud-init reads `guestinfo` first and then ignores the spec.

### VMware notes

- **Check the customization engine** on the first test deployment:
  - `grep -r disable_vmware_customization /etc/cloud/` must say `false` everywhere.
  - `systemctl is-enabled cloud-init` must say `enabled`.
  - Logs: `/var/log/vmware-imc/toolsDeployPkg.log` (open-vm-tools should report the spec as delegated to cloud-init) and `/var/log/cloud-init.log`. `cloud-init status --long` should say `done`.
- If customization does nothing, check the guest OS type (step 1.3) and the number of NICs in the spec against the VM.
- `open-vm-tools` is included. Guest IP, heartbeat and graceful shutdown work.
- **USB passthrough does not work.** STIG blacklists `usb-storage`.
- Old clients and management tools may fail to connect over SSH because of the hardened crypto policy. Upgrade the client; don't weaken the server.

---

## KVM (qcow2)

Built from `rhel98-stig-virtual.toml` as image type `qcow2`. The qcow2 image includes `cloud-init` and `qemu-guest-agent`. It works on plain RHEL KVM (libvirt) and on OpenShift Virtualization.

> **SSH password login:** the image keeps SSH password login as configured, whatever RHEL's cloud-init defaults say. Set `ssh_pwauth: false` in the user-data to allow keys only. The examples below use the minimal set; the full skeleton is in [`cloud-init/`](cloud-init/).

### RHEL KVM (libvirt)

```bash
cp rhel98-stig-*.qcow2 /var/lib/libvirt/images/myhost.qcow2
qemu-img resize /var/lib/libvirt/images/myhost.qcow2 60G

virt-install \
  --name myhost --memory 4096 --vcpus 2 \
  --os-variant rhel9.6 \
  --disk /var/lib/libvirt/images/myhost.qcow2,bus=virtio \
  --network bridge=br0,model=virtio \
  --boot uefi \
  --import --noautoconsole \
  --cloud-init user-data=user-data.yaml,network-config=network-config.yaml
```

Use the highest `--os-variant` your virt-install knows (`osinfo-query os | grep rhel9`).

Example `user-data.yaml`:

```yaml
#cloud-config
hostname: myhost
fqdn: myhost.example.com
ssh_pwauth: true
ntp:
  servers: [ntp1.example.com, ntp2.example.com]
```

Example `network-config.yaml`. The key **is** the interface name: `enp1s0` is the single virtio NIC with `virt-install` defaults. Check it once on a test VM with `ip -br link`. `match: name` is ignored on RHEL; see [`cloud-init/`](cloud-init/README.md#network-examples).

```yaml
version: 2
ethernets:
  enp1s0:
    addresses: [10.0.0.10/24]
    routes: [{to: default, via: 10.0.0.1}]
    nameservers: {addresses: [10.0.0.2], search: [example.com]}
```

Afterwards, log in on the console (`virsh console myhost`), check with `sudo host-setup --status`, set the GRUB password, change the password, and finish.

**Without cloud-init:** leave out `--cloud-init` and run `host-setup` on the console. On first boot, cloud-init looks for a datasource and finds none, which can add a minute or two to the boot. That's expected.

### OpenShift Virtualization

**1. Upload the image once** as a golden PVC:

```bash
virtctl image-upload dv rhel98-stig-1-2-0 \
  --namespace openshift-virtualization-os-images \
  --image-path=rhel98-stig-1.2.0.qcow2 \
  --size=60Gi \
  --storage-class=<storageclass> \
  --access-mode=ReadWriteMany --volume-mode=Block
```

**2. Create VMs by cloning it.** In the console, use **Create → From volume**, or apply YAML like this:

```yaml
apiVersion: kubevirt.io/v1
kind: VirtualMachine
metadata:
  name: myhost
  namespace: myns
spec:
  runStrategy: Always
  dataVolumeTemplates:
    - metadata:
        name: myhost-root
      spec:
        source:
          pvc:
            namespace: openshift-virtualization-os-images
            name: rhel98-stig-1-2-0
        storage:
          resources:
            requests:
              storage: 60Gi
  template:
    spec:
      domain:
        cpu: {cores: 2}
        memory: {guest: 4Gi}
        firmware:
          bootloader:
            efi: {secureBoot: false}
        devices:
          disks:
            - {name: root, disk: {bus: virtio}}
            - {name: cloudinit, disk: {bus: virtio}}
          interfaces:
            - {name: nic0, bridge: {}}
      networks:
        - {name: nic0, multus: {networkName: vlan100}}   # your NetworkAttachmentDefinition
      volumes:
        - name: root
          dataVolume: {name: myhost-root}
        - name: cloudinit
          cloudInitNoCloud:
            userData: |
              #cloud-config
              hostname: myhost
              fqdn: myhost.example.com
              ssh_pwauth: true
              ntp:
                servers: [ntp1.example.com, ntp2.example.com]
            networkData: |
              version: 2
              ethernets:
                enp1s0:                     # the guest's interface name, not the spec's nic0
                  addresses: [10.0.0.10/24]
                  routes: [{to: default, via: 10.0.0.1}]
                  nameservers: {addresses: [10.0.0.2], search: [example.com]}
```

**3.** Open the VM console (`virtctl console myhost -n myns` or the web console), check with `sudo host-setup --status`, set the GRUB password, change the password, and finish.

**OpenShift notes**

- Use a **bridge binding to a NAD** (Linux bridge or OVN localnet) so the VM gets a real IP on the VLAN. The default pod network uses masquerade (NAT) and isn't suitable for infrastructure servers.
- Cloning across namespaces needs RBAC for DataVolume cloning from `openshift-virtualization-os-images`.
- Secure Boot needs the SMM feature in the VM spec. It's off in this example.

### KVM notes

- Use **virtio** for disk and NIC. The `driver` column in `host-setup` should show `virtio_net`.
- Make sure the qemu guest agent channel is present. `virt-install` and OpenShift both add it by default.

---

## Bare metal (ISO)

Built from `rhel98-stig-baremetal.toml`, with cloud-init disabled. **The install is unattended.** The ISO contains one kickstart that's the same for every server installed from it. That kickstart sets the STIG partition layout, the mount options and the audit kernel arguments. Host identity is configured afterwards with `host-setup`.

**The installer picks the target disk itself.** It looks for the **Dell BOSS virtual disk** (BOSS-S1/S2 appear as SATA, BOSS-N1 as NVMe) by its model string, so the same ISO works on server models whose PCI paths differ. What it chose is logged to `/root/ks-pre.log` on the installed host.

If it finds no BOSS disk, or more than one, **it stops rather than guessing** — the screen shows `ERROR: no Dell BOSS virtual disk found` and lists the disks it saw. To point it at a different disk, reboot the installer and add `bossdisk=<name>` (for example `bossdisk=sda`) to the kernel line. If the servers never boot from BOSS, ask the image team for an ISO with the disk pinned.

> ⚠️ **The installer wipes the target disk without asking.** It only ever touches the one disk it selected, but if the server has SAN or FC LUNs attached, unzone them before installing.

### 1. Install with iDRAC

1. In the iDRAC web UI, open the **Virtual Console** and use **Connect Virtual Media → Map CD/DVD** to map the ISO.
2. In **BIOS Settings → Boot Settings**, set **Boot Mode: UEFI**.
3. Choose **Boot → Virtual CD/DVD/ISO** as the next boot and power-cycle the server.
4. The installer runs without input: disk detection, partitioning, install, reboot. The disk it picked is printed on the console near the start (`BOSS virtual disk detected: …`). To look around yourself, press **Alt+F2** for a shell and run `lsblk -o NAME,SIZE,MODEL,TRAN`.
5. When it reboots, **disconnect the virtual media**.

To map the ISO from an NFS share instead of the UI:

```bash
R="racadm -r <idrac> -u <idrac-user> -p <idrac-pass>"
$R remoteimage -c -l <nfs-host>:/export/rhel98-stig-baremetal.iso
$R set iDRAC.ServerBoot.FirstBootDevice VCD-DVD
$R set iDRAC.ServerBoot.BootOnce Enabled
$R serveraction powercycle
# after install:
$R remoteimage -d
```

### 2. Configure with host-setup

Log in on the **iDRAC virtual console** as `localadmin` and run `sudo host-setup`.

1. **Check that the status header shows `STIG mnt: ok`.** If it lists issues, run **option 9**, which fixes mount options, `/dev/shm` and kernel arguments. If it reports *not a separate mount*, the install did not use the STIG layout: report it to the image team and reinstall.
2. Work through the menu: hostname, network (bonds and VLANs through option 6), DNS, NTP, GRUB password. Then finish.
3. Run a compliance scan (see [Verifying compliance](#verifying-compliance)).

### Bare metal notes

- **The install stops with `no Dell BOSS virtual disk found`.** Detection waits up to 30 seconds for slow controllers before giving up. If it still fails, the server doesn't present a BOSS virtual disk: the BOSS card may be in non-RAID mode (so the two M.2 drives show up raw instead of as one virtual disk), or the server boots from something else. The screen lists the disks it saw and the exact vendor/model string it compared against `BOSS` for each — reboot and add `bossdisk=<name>` to the kernel line for the one you want.
- Interface names are long (`eno12399np0`, `ens1f0np0`). The `host-setup` list shows altnames, MAC and driver, so you can match ports to cabling. In iDRAC, **System → Network Devices** shows the MAC address for each port.
- **For LACP bonds and VLANs,** use menu option 6 (nmtui). Create the bond first and the VLANs on top, then set IP and DNS on the final interface.
- Leave the gateway empty on storage NICs (iSCSI, NFS, backup networks).
- USB storage is blocked once the system is installed. Use iDRAC virtual media for later work.

---

## Desktop (ISO)

Built from `rhel98-stig-desktop.toml`. **The install is unattended and wipes a disk** — read the disk selection rule below before booting it on anything.

Same STIG baseline as the servers, same `host-setup`, same FIPS 140-3 constraint on SSH keys. What differs:

| | Desktop image |
|---|---|
| Session | GNOME on Wayland, GDM login. Boots to `graphical.target` |
| Accounts | **Only** the break-glass `localadmin`. No `svc-satellite`, no Satellite management. Everyday users are expected to come from an Active Directory join, done after install |
| `sudo` | `localadmin` is prompted for its password, unlike the server images where `svc-satellite` has passwordless sudo |
| Applications | Firefox, LibreOffice, Files, Terminal, Text Editor, Document and Image viewers, Archive Manager, Disks, Passwords & Keys, printing support |
| Identity tooling | `sssd`, `realmd`, `adcli`, `krb5-workstation` installed ready for `realm join` |
| USB devices | `usbguard` is enabled. Keyboards, mice and USB hubs are allowed; **everything else is blocked**, including USB storage. Ask the image team to extend the policy rather than disabling the service |

### Disk selection ⚠️

The installer picks the **first fixed internal disk of at least 60 GiB**, in kernel-name order (`nvme0n1`, then `sda`, `sdb`, `vda`). It **erases that disk completely**.

- USB-attached disks are skipped, so booting from a USB stick is safe.
- If no disk qualifies, the install **stops** and tells you what it found. It never falls back to a smaller or removable disk.
- On a machine with more than one internal disk it takes the first, which may not be the one you want. Pin it by adding `desktopdisk=<name>` (for example `desktopdisk=nvme0n1`) to the installer's kernel line.

Check what it chose afterwards: `cat /root/ks-pre.log`.

### Partition layout

| Mount | LV | Size | Options |
|---|---|---|---|
| `/` | `rootlv` | 14 GiB | |
| `/home` | `homelv` | 10 GiB, **grows** into the rest of the disk | nodev, nosuid |
| `/var` | `varlv` | 8 GiB | nodev, nosuid |
| `/var/log` | `varloglv` | 4 GiB | nodev, nosuid, noexec |
| `/var/log/audit` | `auditlv` | 4 GiB | nodev, nosuid, noexec |
| `/tmp` | `tmplv` | 3 GiB | nodev, nosuid, noexec |
| `/var/tmp` | `vartmplv` | 3 GiB | nodev, nosuid, noexec |
| swap | `swaplv` | 4 GiB | |

`/boot` is a plain 1 GiB partition. Because `/home` grows to fill the disk, **`rootvg` has no free space left** — unlike the server images, you cannot `lvextend` another volume later without adding a second disk. Size the machine accordingly.

### After installing

1. Log in at GDM as `localadmin` with the console password from the image team.
2. Open a terminal and run `sudo host-setup` — hostname, network, DNS, NTP, GRUB password. Change the `localadmin` password when prompted.
3. Join the domain if this workstation uses AD, then log out and back in as a domain user.

The screen lock, idle timeout, login banner and hidden user list on the GDM greeter are all applied by the STIG profile. Don't turn them off in GNOME Settings; they are enforced and a scan will flag it.

## Day-2 management with Satellite

After `host-setup`, Satellite owns ongoing configuration: patching, Ansible roles and remote execution jobs.

**What's baked in**

| Item | Value |
|---|---|
| User | `svc-satellite`. No password (locked), not in `wheel`. |
| Login | SSH key only: the Satellite REX key is in `~svc-satellite/.ssh/authorized_keys`. |
| Privilege | `/etc/sudoers.d/svc-satellite`, which grants `NOPASSWD: ALL`. |
| STIG exception | `sudo_remove_nopasswd` is tailored out, because NOPASSWD is required for an account with no password. See [exceptions.md](exceptions.md) for all documented exceptions. |

**1. Register the host.** In Satellite, go to **Hosts → Register Host**, choose the host group, activation key and location, and copy the generated `curl … | bash` command. Run it on the host:

```bash
sudo bash -c 'curl -sS --cacert /path/to/katello-server-ca.crt "https://satellite.example.com/register?..." | bash'
```

Leave **Setup REX** enabled. If the host registers through a Capsule, this also deploys that Capsule's REX key.

**2. Point remote execution at the service account.** Do this once, on the host group or globally (Administer → Settings → Remote Execution):

| Parameter / setting | Value |
|---|---|
| `remote_execution_ssh_user` | `svc-satellite` |
| `remote_execution_effective_user_method` | `sudo` |
| `remote_execution_effective_user` | `root` |

**3. Test** with a job: **Run Job → Commands → Run Command**, using `id; sudo -n true && echo sudo-ok`.

**Rules for the account**

- Don't use it interactively, don't give it a password, and don't add it to `wheel`.
- Don't remove or edit it on individual hosts. Changes go through the blueprint.
- If REX stops working on a host, check from the console:

  ```bash
  sudo -l -U svc-satellite                         # should show NOPASSWD: ALL
  sudo chage -l svc-satellite                      # password/account expiry: never
  sudo cat ~svc-satellite/.ssh/authorized_keys     # Satellite / Capsule key(s)
  ```

  If `chage` shows an expiry date, fix it with `sudo chage -M -1 -I -1 -E -1 svc-satellite`. An expired account is refused even with a valid SSH key.

## Verifying compliance

Run a scan any time:

```bash
sudo oscap xccdf eval \
  --profile xccdf_org.ssgproject.content_profile_stig \
  --report /root/stig-report.html \
  /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml
```

A freshly set-up host should score in the high 90s. A few rules are always manual or environment-specific, so don't expect 100%.

**Documented exceptions.** A few rules are excluded from the build, so a scan with the untailored profile reports them as failed. That's expected; don't "fix" them. Each is an **open STIG finding**: carry it in your POA&M, or get it accepted as a risk, before an accreditation review. [exceptions.md](exceptions.md) lists them, which images each applies to, and why.

### Kerberos and GSSAPI

The STIG requires `GSSAPIAuthentication no` in `sshd_config`. This image deliberately leaves it **on**, because Kerberos SSH login is a requirement here. If you are presenting these hosts for accreditation, this is the exception to raise first, with these compensating controls:

- Kerberos runs under the FIPS crypto policy, so only AES enctypes are negotiated: `aes256-cts-hmac-sha384-192` and `aes128-cts-hmac-sha256-128`, plus `aes256-cts-hmac-sha1-96` and `aes128-cts-hmac-sha1-96` on the VMware, KVM and desktop images, whose `AD-SUPPORT` sub-policy adds them for Active Directory. RC4 and single-DES are unavailable.
- Every other SSH authentication restriction in the STIG is still enforced; GSSAPI is an addition, not a relaxation.
- Reach the hosts' SSH port from the management network only.

Confirm what the host actually negotiates:

```bash
sudo sshd -T | grep -i gssapi              # expect: gssapiauthentication yes
cat /etc/crypto-policies/back-ends/krb5.config   # permitted_enctypes, set by the crypto policy
```

### FIPS 140-3

FIPS mode is enabled at build time by the image blueprint, **not** by the STIG profile. The profile's `sysctl_crypto_fips_enabled` rule only *checks* `/proc/sys/crypto/fips_enabled`; it has no remediation, and SSG is explicit that turning FIPS on after installation is not supported. The kernel therefore boots with `fips=1 boot=UUID=…`, set at build time. Check it on any host:

```bash
fips-mode-setup --check            # expect: FIPS mode is enabled.
cat /proc/sys/crypto/fips_enabled  # expect: 1
update-crypto-policies --show      # expect: FIPS:AD-SUPPORT:STIG (bare metal: FIPS:STIG)
```

Not plain `FIPS`: the base policy comes from FIPS mode, and sub-policies then modify it:

| Sub-policy | Images | Effect |
|---|---|---|
| `AD-SUPPORT` | VMware, KVM, desktop | Adds the AES-SHA1 Kerberos enctypes (`aes256-cts-hmac-sha1-96`, `aes128-cts-hmac-sha1-96`), the strongest Active Directory supports. Without it, `realm join` and AD logins fail in FIPS mode. |
| `STIG` | all | The STIG profile's own module (`/etc/crypto-policies/policies/modules/STIG.pmod`). Narrows SSH ciphers and MACs. |

Seeing plain `FIPS` means the STIG remediation didn't complete. `AD-SUPPORT` is a documented STIG exception; see [exceptions.md](exceptions.md). If a host has no AD requirement, `sudo update-crypto-policies --set FIPS:STIG` and a reboot remove it, and the scan then fails `configure_crypto_policy` instead, because the image's tailoring expects `AD-SUPPORT`.

`host-setup --status` shows the same thing on its `FIPS` line.

**This changes which SSH keys work.** Ed25519 is not a FIPS-approved algorithm, so RHEL 9 in FIPS mode rejects `ssh-ed25519` keys for both host and user authentication. Use:

| Key type | Usable in FIPS mode |
|---|---|
| RSA, 3072 bits or more | Yes |
| ECDSA P-256 / P-384 | Yes |
| Ed25519 | **No** |

```bash
ssh-keygen -t rsa -b 3072 -C "localadmin@<area>" -f localadmin_<area>
```

If an existing area key is Ed25519, it must be regenerated before the first STIG image is deployed — otherwise `localadmin` cannot log in at all. Other things that break under FIPS: MD5 and SHA-1 signatures, TLS below 1.2, and unsigned or non-FIPS third-party crypto modules.

To scan with the same tailoring the build used, add `--tailoring-file` with the file Image Builder stores in the image (`/oscap_data/tailoring.xml`; older releases used `/usr/share/xml/osbuild-oscap-tailoring/tailoring.xml`) and use the profile `xccdf_org.ssgproject.content_profile_stig_tailored`. The source it was generated from is `/etc/stig-tailoring.json`.

```bash
sudo oscap xccdf eval --profile xccdf_org.ssgproject.content_profile_stig_tailored \
  --tailoring-file /oscap_data/tailoring.xml --report r.html \
  /usr/share/xml/scap/ssg/content/ssg-rhel9-ds.xml
```

## Day-2 operations

### Growing disks

There's free space in the volume group. To grow a filesystem online (XFS can grow but can't shrink):

```bash
sudo vgs                                       # check VFree
sudo lvextend -r -L +5G /dev/<vg>/<lv>         # e.g. /var
```

If you grew the virtual disk, grow the partition and PV first. On cloud-init boots, the partition may already have been grown, so check with `lsblk` first.

```bash
sudo growpart /dev/<disk> <partnum>     # cloud-utils-growpart, or use parted
sudo pvresize /dev/<disk><partnum>
```

### After patching

AIDE reports every changed binary after `dnf update`. Once you've reviewed the changes, rebaseline:

```bash
sudo host-setup        # menu option 8
```

### Known side effects of STIG hardening

| Symptom | Cause |
|---|---|
| Installers or scripts fail with "Permission denied" in `/tmp` | `noexec` on `/tmp` and `/var/tmp`. Use `TMPDIR=/opt/…`. |
| `sudo host-setup` says `command not found` | Images before 3.1.0 only. RHEL's default sudo `secure_path` omits `/usr/local/sbin`. Use `sudo /usr/local/sbin/host-setup`, or `sudo -i host-setup`. |
| `sssd.service` failed at boot, `status=4/NOPERMISSION` | Images before 3.2.2 only. Not a permissions problem — systemd prints the generic name for exit code 4, which is sssd's "No domain is enabled". The STIG profile writes an `/etc/sssd/sssd.conf` with no domain, and `sssd-common`'s preset enables the unit. Harmless: local and key-based login are unaffected. Fixed from 3.2.2 by shipping the unit disabled; `realm join` enables it. |
| `Permission denied` for everyone, keys included, on SSH and the console | `localadmin` is locked by `faillock` (three wrong passwords, permanent). If another `wheel` account exists, run `sudo faillock --user localadmin --reset`. If not, recover offline: attach the disk to another VM or boot RHEL install media in rescue mode, mount the root LV, read `dir =` from `etc/security/faillock.conf`, and delete the `localadmin` file in that directory. |
| Old SSH client can't connect | FIPS crypto policy. Upgrade the client. |
| SSH key refused, `localadmin` can't log in at all | The key is Ed25519, which FIPS mode rejects. Regenerate as RSA-3072 or ECDSA. See [FIPS 140-3](#fips-140-3). |
| Third-party agent or VPN fails to start | It uses a non-FIPS crypto module. Check `journalctl -u <unit>` for a FIPS self-test failure. |
| MD5 or SHA-1 checksums fail | Not available in FIPS mode. Use SHA-256. |
| SSH password login refused | The user-data has `ssh_pwauth: false`. Use the area key. |
| Network settings revert after a reboot (VMware or KVM image) | cloud-init re-applied its config because setup was never finished. Fix the network, then run `sudo host-setup --skip`, which locks cloud-init. |
| VMware customization spec not applied | Wrong guest OS type, NIC count mismatch, `guestinfo` user-data also set (it wins), or cloud-init disabled. See [VMware notes](#vmware-notes). |
| SSH key login refused for `localadmin` | Wrong area image or key. Check `~localadmin/.ssh/authorized_keys` on the console. |
| USB stick not detected | `usb-storage` is blacklisted. |
| Changing audit rules has no effect | Audit rules are immutable (`-e 2`). Reboot to apply. |
| New files not readable by others | umask is 077 (STIG `var_accounts_user_umask`). |
| Satellite REX job fails with "Permission denied (publickey)" | The Capsule's key is missing from `~svc-satellite/.ssh/authorized_keys`, or the account has expired. See [Day-2 management](#day-2-management-with-satellite). |

**Need an exception?** An exception is made only when a STIG control stops something we need from working. Ask the image team: they document what breaks, why it's needed and why loosening the restriction is acceptable in [exceptions.md](exceptions.md), and build it into the next image release. Never change hardening by hand on individual hosts: an undocumented change is an unrecorded finding, and the next scan reports it.

## License

Copyright 2026 Red Hat Consulting Services. Licensed under the Apache License 2.0;
see [LICENSE](LICENSE) and [NOTICE](NOTICE).
