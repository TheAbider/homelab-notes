# ESXi, and the HP Z840 it runs on

A single ESXi 8.0 host without vCenter, mostly driven with `govc` 0.56.

## The host

### Don't count on "Shut down" to wait for the VMs

Once the host powered off 8 seconds after it had told the last VMs to shut down, with the firewall still running. Shut the VMs down yourself, wait, then the host.

### A passed-through card in another slot is another address

The VM that had it then doesn't start: "Module 'DevicePowerOn' power on failed". Edit the VM, remove the empty PCI device, add the card again.

### The host's processor display counts the plain clock

36 cores at 2.1 GHz are shown as 75 GHz. They run faster than that and have two threads each, so 108 % is possible with nothing wrong. CPU ready is the number that tells you whether machines wait.

### A new version that's switched off during its first start is gone

The screen stays black for minutes at that start. Leave it alone. If it's too late, install it again, the file is still there.

### The standard image removes the vendor's add-on

After updating from HPE's custom image with VMware's standard profile, no add-on was left. Check whether you need its drivers before you do it.

### Stopping SSH doesn't end the sessions that are open

And with `ESXiShellTimeOut` at 0, SSH that was started once stays on.

### A port is open if any enabled ruleset opens it

TCP 902 is in two of them. The allowed addresses I had set in one meant nothing, because the other let everybody in. Read `esxcli network firewall ruleset rule list` and `allowedip list` together.

### `vpxuser` logs in from 127.0.0.1 every few minutes

Without any vCenter. It's one of ESXi's own services, so leave localhost out of a login alert.

### Untagged port groups can sit on several vSwitches

A list of "untagged networks" has to name the vSwitch.

## VMs

### A VM with a passed-through PCI card can't gain or lose a device while it runs

"The hot-plug operation failed." Plan a shutdown for a new network adapter. An adapter that's added while the VM is off gets its MAC address only at power-on.

### USB devices disappear after a power cut

A device you've passed through comes back only because of a line `usb_xhci.autoConnect.deviceN`, and ESXi removes that line if the device isn't at the same port within 10 seconds of the start. My UPS cable had moved by one port. Saving the VM's settings in the Host Client can take the line away as well. Write it by vendor and product, with `autoclean:0`, in a save of its own:

```
usb_xhci.autoConnect.device0 = "vid:0764 pid:0601 autoclean:0 virtPath:usb_xhci.autoConnect.device0 version:5"
```

Then prove it with a real power-off of the VM.

### What a VM with a hung disk looks like

SSH connects and stops at "banner exchange". The heartbeat is red and the Tools are "not running", but the VM uses CPU. Disk reads and writes are 0 while the network still moves. Nothing inside restarts it. `govc vm.power -reset` does. `-r` only asks the guest nicely and is refused.

### Moving a disk, not the VM

Registering a VM again gives it a new ID, and the backup program starts over with a full backup. Power off, `govc datastore.cp` the disk, attach the copy, power on. Say `-link=false` to `govc vm.disk.attach`, or you get a delta disk on top of the one you named. A VM of mine ran on one for 14 hours without anybody noticing.

### Taking a disc out of a running VM pauses it

Until somebody answers the question in the Host Client. The small picture of the console there is an old one, too.

### The Host Client gives a new VM the old BIOS

Pick EFI before you install the system. To boot an installer again on a VM that has a half-finished system, detach its disk and attach an empty one. A new `nvram` file isn't enough.

### Seeing the console without the Host Client

`https://HOST/screen?id=VMID` returns a picture. `govc vm.console -capture shot.png VM` does it too, and `govc vm.keystrokes` types.

## govc and esxcli

- Write flags as `-flag=value`. In PowerShell, put one with a dot in its name in quotes (`'-net.adapter=vmxnet3'`), or it's split there.
- A port group's VLAN is `-vlan` when you add it and `-vlan-id` when you change it.
- `host.esxcli` doesn't escape `&`. Set the syslog URL with `host.option.set Syslog.global.logHost` instead.
- An NTP list is refused through the API and accepted by `esxcli system ntp set -s ... -s ...`. It then takes some minutes until the clock is called synchronized.

## Logs and numbers

- ESXi sends the old syslog format unless the address says otherwise: `tcp://HOST:514?formatter=RFC_5424&framing=octet_counting`.
- It sends some empty kernel messages, which a strict parser reports as errors.
- Over SNMP, datastores have a UUID, not a name. A datastore that's made anew gets a new one, and your alert goes quiet.
- An alert on free space should come before the backup program starts to complain. Veeam does that below 10 %.

## HP Z840

### The first picture comes from the card in slot 2

If a KVM shows black, look at which card it's plugged into.

### HP's own front panel plug belongs on P5

Without it the fans run at full speed.

### A KVM's keyboard works on the board's old USB 2.0 plug only

On the USB 3.0 plug the server doesn't see a keyboard.

### Five red beeps are a memory stick that isn't seated

HP's list: 2 too hot, 3 processor, 4 power, 5 memory, 6 graphics.

### Through a KVM the BIOS can freeze on a list of values

Pressing Enter on a `[value]` did it both times I tried, and only the power button helped. Changing settings with HP's own settings file from a USB stick works. The file has to hold every setting, because HP puts the missing ones back to their defaults.
