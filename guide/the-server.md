# The server

An old workstation with two processors, plenty of memory, and VMware ESXi 8.

```mermaid
---
config:
  look: classic
  theme: base
  htmlLabels: false
  flowchart: {wrappingWidth: 900, padding: 16, diagramPadding: 10, nodeSpacing: 30, rankSpacing: 42}
  themeVariables: {primaryColor: "#1b2733", primaryTextColor: "#e6edf3", primaryBorderColor: "#3fb68b", lineColor: "#7d8794", clusterBkg: "#8b949e1f", clusterBorder: "#8b949e80", titleColor: "#737d88", edgeLabelBackground: "#303a46"}
  themeCSS: ".node rect, .cluster rect {rx: 8px; ry: 8px} .edgeLabel rect, .edgeLabel .background {opacity: 1; fill: #303a46; rx: 5px} .edgeLabel text, .edgeLabel tspan {fill: #e6edf3; font-size: 14px} .cluster-label text, .cluster-label tspan {font-weight: 600} .cluster[id$=-vms] .cluster-label {translate: -21px 0} .cluster[id$=-hw] .cluster-label {translate: -48px 0}"
---
flowchart LR
  subgraph hw["The hardware"]
    nic["Network cards"]
    usb["UPS, by USB"]
    ssd1["First SSD"]
    ssd2["Second SSD"]
    hba["Disk controller"]
    gpu["Graphics card"]
  end
  subgraph vms["The virtual machines"]
    fw["Firewall"]
    ups["UPS software"]
    dns1["DNS 1"]
    dns2["DNS 2"]
    nas["NAS"]
    docker["Docker"]
  end
  nic -->|"all networks"| fw
  usb --> ups
  ssd1 --> dns1
  ssd2 --> dns2
  hba -->|"handed over whole"| nas
  gpu -->|"handed over whole"| docker
```

## What gets a VM

### Only what has to stand on its own

The firewall, the NAS, two DNS servers, the backup server, the UPS software, and one VM for everything that runs in Docker. Each VM is one more system to update, watch and back up. A new app becomes a container, not a VM.

### The backup server shares nothing with what it saves

It has a VM and a disk of its own, and its logins aren't used anywhere else. Whoever gets into the apps doesn't get the backups with them.

### The UPS software is the smallest VM and starts first

It has to be there before anything else and go down after everything else.

## The hardware

### The NAS gets the whole disk controller

It's passed through as a card, so ZFS sees the real disks with their serial numbers and their health. Take a plain host bus adapter, not a RAID card, and have the disks' cables go to that card only. There are [a few traps with passed-through cards](../notes/esxi.md#vms).

### A VM with a passed-through card takes all of its memory at once

ESXi reserves it when the VM starts. Add those up first and see what's left for the others.

### Share processors, don't share memory

I've given out more virtual processors than the machine has threads. That's fine, because the VMs are rarely busy together. Memory is different: when it runs out, the host swaps, and everything gets slow at once.

### Give the VMs' disks their full size

A thin disk grows until the datastore is full, and then every VM on it that wants to write stops. A thick one takes its space on the first day, and you see right away what doesn't fit.

### Two SSDs, with the two DNS servers on different ones

If one SSD dies, half of the VMs are gone and the house still has DNS.

## Starting and stopping

| | VM | It waits for |
|---|---|---|
| 1 | UPS software | nothing |
| 2 | firewall | nothing |
| 3 | DNS 1, then DNS 2 | the firewall |
| 4 | NAS | its disks |
| 5 | backup server | the NAS |
| 6 | Docker | the NAS and its shares |

Down goes the other way around, each one shut down by its own system. [Power](power.md) is about that part.

### The start order is a hint, not a promise

"Two minutes after the NAS" doesn't know that the NAS is still looking for its disks. The Docker VM checks for itself whether the share is there before it starts a container. [Docker](docker.md#waiting-for-the-nas) has the script.

### Keep a way in that needs none of the VMs

The firewall is one of them, and so is DNS. Give the host's own page an address you can reach with a cable and a fixed address on your laptop, and try it while everything's fine. If the server stands somewhere else, you also want its screen and keyboard over the network: Intel AMT, iDRAC, iLO, or a small KVM box.

## Proxmox VE instead of ESXi

It's where I want to end up. It's open source, it gets its updates like any Debian system, ZFS is built in, and it has a [backup server](backups.md#proxmox-backup-server) of its own. It's free without support: you only have to switch to the [no-subscription package source](https://pve.proxmox.com/pve-docs/chapter-sysadmin.html#sysadmin_no_subscription_repo) after the installation, which Proxmox doesn't recommend for production. I'm still on ESXi because a move touches every VM, and two of them are the firewall and the NAS.

I haven't done it yet. This part comes from [Proxmox's documentation](https://pve.proxmox.com/pve-docs/), and I'll correct it when I have.

### What things are called there

| ESXi | Proxmox VE |
|---|---|
| virtual switch, one port group per VLAN | one Linux bridge marked "VLAN aware", and the VLAN's number on each VM's network card |
| port group with VLAN 4095, for the firewall | the same bridge without a number: that card gets every VLAN |
| datastore | storage: LVM-thin, ZFS or a folder |
| VMware Tools | QEMU guest agent |
| VMXNET3 and PVSCSI | VirtIO network card and VirtIO SCSI |
| PCI passthrough, a switch in the host's page | the same, once the IOMMU is on |
| autostart | "Start at boot", "Start/Shutdown order", "Startup delay" |
| the Host Client | a web page on port 8006 |
| `esxcli`, `vim-cmd`, `govc` | `qm`, `pct`, `pvesh` |

### The networks

One bridge carries all VLANs. The host's own address sits on the admin VLAN, number 110 here. In `/etc/network/interfaces`:

```
auto vmbr0
iface vmbr0 inet manual
    bridge-ports eno1
    bridge-stp off
    bridge-fd 0
    bridge-vlan-aware yes
    bridge-vids 2-4094

auto vmbr0.110
iface vmbr0.110 inet static
    address 192.0.2.11/24
    gateway 192.0.2.1
```

### The VMs

```
qm set 101 --net0 virtio,bridge=vmbr0            # the firewall: every VLAN
qm set 105 --net0 virtio,bridge=vmbr0,tag=120    # Docker: one VLAN
qm set 104 --hostpci0 0000:01:00,pcie=1          # the NAS: the whole disk controller
qm set 101 --onboot 1 --startup order=1,up=30    # first to start, last to stop
qm set 105 --onboot 1 --startup order=6,down=300 # last to start, with five minutes to stop
```

Passing a card through needs VT-d (or AMD's version of it) switched on in the BIOS, and the card in an IOMMU group of its own. `dmesg | grep -e DMAR -e IOMMU` says whether it's on. `pcie=1` needs the VM to be a Q35 machine.

A VM without a number in the start order starts after all the others that have one. At shutdown the order runs backwards. A VM that hasn't stopped after three minutes is switched off, unless you give it more time with `down`.

### Moving the VMs over

- With a second machine: Proxmox reads VMs straight from a running ESXi. Add it under Datacenter, Storage, Add, ESXi, and use its Import panel. That takes ESXi 6.5 to 8.0. Encrypted disks and disks on vSAN can't come along, and old snapshots make it slow. The [migration page](https://pve.proxmox.com/wiki/Migrate_to_Proxmox_VE) has the details.
- With one server only, there's no running ESXi to read from once Proxmox is on it. Then the way goes through the backup: Veeam can [restore a VMware VM to Proxmox VE](https://helpcenter.veeam.com/docs/vbr/userguide/restore_prox.html). The backup server and its disk have to be somewhere else for that day.
- Write down each VM's firmware and MAC address first. A VM that started with UEFI needs UEFI again, and your DHCP server knows the old MAC address.
- Inside Linux the network card gets another name. A fixed address then belongs to a card that no longer exists, so have the VM's console open for the first start.
- Windows needs the VirtIO driver before it can start from a VirtIO disk. Let it start from a SATA disk, add a second small VirtIO disk, install the driver, and switch then.
- The NAS's data disks don't move at all. The new VM gets the same controller, and only its small system disk has to come along.
- Firewall last, because you need the internet for all the rest.
