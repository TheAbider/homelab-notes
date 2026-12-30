# UniFi

UniFi Network 10.6 and 11.1 in UniFi OS Server on a Debian VM, one US 8 60W, one access point.

## Switch ports and networks

### A new network is missing from every profile with a custom list

I made a management network, and the trunk profile left it out by itself. Then I moved the access point and the switch onto it through the API. Both dropped off for good, because their uplink threw that VLAN away, and the controller couldn't undo it either. The page refuses such a move, the API doesn't. After making a network, open the trunk's profile, and read it back before you move a device.

### Picking a native network leaves "allow all" for tagged ones

A device on that port that tags its frames can join any other network. Set Tagged VLAN Management to Block All in the same edit.

### Disabling and enabling a port in the page resets it

It came back as "forward all" on the default network. Set the port once and leave it. Read it back after any change in the page.

### The form for a new network has DHCP Guarding switched on, with a server filled in

If your DHCP server is somewhere else, the switch would throw its answers away. Uncheck it, and compare with the settings of a network that works.

### Port security works, and "disabled" is a form of it

With one MAC address set, a strange one got nothing at all on a US 8 60W. A disabled port is one with port security on and an empty list, which matters if you set ports through the API.

## Wi-Fi

### A device chooses its band by signal, not by how full the band is

A streaming box sat on a 2.4 GHz radio that was 92 % busy while 5 GHz was idle, because 2.4 GHz was stronger at the TV. Band steering helps only for makers UniFi has on its list. A cable, a closer access point or a 5 GHz-only name does help.

### Auto channel can pick one between 1, 6 and 11

It took channel 10, right beside two loud neighbors on 11. A fifth of everything had to be sent again. On channel 6 the same device linked at more than twice the speed. Look at the neighbors and set it yourself.

### Private passwords (PPSK) don't work on 6 GHz

One name with several passwords, each leading to its own network, needs WPA2, and 6 GHz needs WPA3. UniFi's own page says so. To sort devices on a name that keeps 6 GHz, there's RADIUS MAC authentication. I've set that up but haven't seen it work on 6 GHz yet.

### With private passwords on, the name's own password still exists

And it leads to the default network, whatever you send through the API. Make it a random one that nobody has.

### A name made through the API doesn't have the settings of your other names

Mine came without band steering and with a minimum rate of 1 Mbit/s. Compare it with a good one, setting by setting.

### The number of names per band is limited

Four on some access points. Plan with passwords and networks instead of another name.

### U6 LR: Wi-Fi 6 on 5 GHz only

On 2.4 GHz every client shows 802.11n.

## Controller

### It limits sign-ins, not just wrong ones

About seven good logins within two minutes, one per run of a script, gave "You've reached the login attempt limit". It's over after a while. Do everything in one session.

### Reading and writing go by different paths

`PUT rest/device/ID` stores a change, `GET` on the same path is a 404. Read it from `stat/device`. For a change of channel send the whole radio table, with numbers as strings.

### It updates itself around midnight and signs everybody out

Don't leave half a form open then.

### Log in through a reverse proxy: 403

Caddy sends the upstream its own name as the Host header, and UniFi refuses it. `header_up Host {host}` fixes it.

### Adopting a switch that sits in front of the firewall

It needs TCP 8080 and UDP 3478 to the controller, for good, not only for the adoption. Give the controller a name that leads to the right place from both sides.
