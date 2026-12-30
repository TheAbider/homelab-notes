# UPS and shutting everything down

A CyberPower UPS on USB, PowerPanel Business 4.12 and 4.13 in a small Linux VM, one ESXi host.

### Pull the plug once

It's the only test that counts. Mine looked fine in every check and shut nothing down in two real power cuts, because an update had turned the list of VMs off. After I'd fixed that, I pulled the plug and watched it work.

### Read everything back after a save in PowerPanel

Changing one number under "Local Host Shutdown Requirements" took the Telegram command off all 13 events, in a table the page doesn't even show in that mode. Compare the whole configuration, not only the number you meant.

### New hardware changes what "minutes left" means

The shutdown starts at a fixed estimate. New processors that draw more brought the estimate under full load close to that number with the battery full, and a flicker of two seconds could have started a whole shutdown. Read the estimate at different loads for a day after any change of hardware.

### A lost USB link has a name you may not expect

PowerPanel reports it as `EVENT=COMMUNICATION_FAILURE` with `EVENT_CONDITION=LOST_IN_LOCAL`, and it runs nothing when the link comes back. It also happens for some seconds at every start. Alert when it's been gone for three minutes.

### Over SNMP, `battery replace` reads 1 when all is well

1 is "no", 2 is "replace it".

### The installer adds firewall rules for every address, at every update

Eleven of them on Linux, next to the narrow ones I had made. Look at `ufw status numbered` after each update.

### PowerPanel 4.12.2 wrote its settings into the system log while it updated

A password field was among them. If your logs go to a central store, it went there too. Check yours, and change that password.

### The router needs a battery too

Without one, every short dip takes the internet away for minutes, and you may come back with another public address. The message about the power cut doesn't get out either.
