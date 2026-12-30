# Caddy, Cloudflare and Nextcloud

## Caddy

### A bare `respond` runs after every `handle`, wherever you write it

Caddy sorts directives into its own order. A guard at the top of a site, `respond @outside 403`, never ran on a site with `handle` blocks, for six days. Put it into a `handle` of its own that comes first. Check the order with `caddy adapt`, and with a request from outside the list to a name behind the guard.

### With all capabilities dropped, the official binary doesn't start

"operation not permitted". It carries `cap_net_bind_service` as a file capability. Remove it in your image (`setcap -r /usr/bin/caddy`) and set `net.ipv4.ip_unprivileged_port_start: 0` for the container.

### Behind a proxy, some apps want the original Host

Caddy sends an HTTPS upstream its own address as the Host header. Add `header_up Host {host}` for apps that compare it with the browser's Origin.

### `caddy validate` checks the Cloudflare token's form

Use a made-up one of 40 letters and digits when you validate somewhere else.

## Cloudflare

### Bot Fight Mode can't be skipped for one hostname on the free plan

Only an IP Access rule exempts a sender, and it exempts that address from everything else as well. Test a new sender from the sender itself.

### An error page can look like success to a script

A challenge is a 403 with the header `cf-mitigated: challenge`. A Worker over its daily limit answers with an HTML page and the code inside. Count a check-in only when the answer's first line is what your own code sends.

### A new rule needs some seconds

Requests it should block went through for about 20 seconds after the API had said yes.

### Workers KV: 1,000 writes a day on the free plan

For the whole account. A Worker that writes at every five-minute run spends 288 of them. Write only what changed, and write the state before you send the message, or a refused write makes it repeat the message every five minutes.

### Uploading a whole Worker through the API doesn't promise to keep its secrets

List each one as `{"type": "inherit", "name": ...}` and add `?bindings_inherit=strict`, so Cloudflare refuses the upload rather than drop one. Without `compatibility_date` you silently get 2021-11-02.

### A Custom Domain for a Worker publishes its name

It gets a certificate for exactly that name, and those are in public logs forever. A route on a first-level name uses the wildcard certificate.

### A webhook destination keeps its old address

The update says success and changes nothing. Make a new one, move the policies, delete the old one.

### `cloudflared` can reach whatever its container can reach

Put it on a network with nothing but the app it serves, and check that from inside.

## Nextcloud

### At log level "debug" it writes typed passwords into the log

A wrong login by an app is logged there with a stack trace, and the arguments are in it. At the usual level, a wrong login by an app isn't logged at all. To see both kinds, let one harmless line through instead. It comes from the protection against brute force and has the address and no name:

```sh
occ config:system:set log.condition matches 0 message --value='Bruteforce attempt from'
occ config:system:set log.condition matches 0 loglevel --value=1 --type=integer
```

### `occ app:update --all` can stop halfway

Nextcloud then waits for a database upgrade. Background jobs stop without a word, sync clients are refused, and `status.php` still answers 200. `occ upgrade` finishes it. Have your check look for `"maintenance":false` and `"needsDbUpgrade":false` in the answer.

### `occ user:resetpassword` signs phones and computers out

Each device's token holds the password of the day it signed in. Changing it in the browser updates them, this command doesn't.

### MariaDB 11.4 and newer keep every binary log while they wait for a replica

There isn't one. 175 logs, 13 GB. `slave_connections_needed_for_purge = 0` on a server without replicas.

### Raising `tmp_table_size` doesn't cure "temporary tables on disk"

Nextcloud's queries use TEXT columns, and MariaDB writes those to disk whatever their size. Measured before and after: 25.7 % and 25.8 %.

### One huge log line makes "Errors in the log" take minutes

The check reads the log backwards in small pieces. Four lines of 12 to 25 MB, written during an upgrade, made `occ setupchecks` take 209 seconds. Rename the log.

### Removing HaRP leaves AppAPI pointing at it

`occ app_api:daemon:unregister NAME`, then `occ config:app:delete app_api default_daemon_config`.
