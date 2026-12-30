# Alerts, metrics and logs

Grafana 13, Prometheus 3, Loki 3 with Alloy (Promtail before that), Telegraf, Uptime Kuma 2, and messages to a Telegram group.

## Alerts in general

### An alert setup can look complete and deliver nothing

My NAS had e-mail alerts switched on and no mail server configured. Its critical alerts went nowhere for weeks. Send a test and watch it arrive.

### An empty answer isn't "all good" and isn't "nothing newer"

An API can answer 200 with an empty list after a rename or behind a limit. My update checks would have said "up to date" forever. No answer is "can't tell", and that has to be said out loud.

### Alert on the state, not on a count of events

A disk that's out makes no more events, so a rule that counted them said "resolved" a day later, while the pool was still missing a disk. The other way round, a rule that counts over 24 hours keeps ringing long after everything's fine. Have something log the state every minute and look at the latest line.

### A proof goes stale when its example ages out

I test a rule by forcing it over the last three days. Three of those tests leaned on single events, and once those were older than that, they proved nothing. Lean on lines that come every day.

### An update can take an alert's data away

One of my rules read log lines that existed only because of a bug. The vendor fixed the bug, the lines stopped, and the rule went quiet, which looks like health. Before an update, list what each alert reads. Afterwards, see that it still arrives.

### The message about a power cut is the one that doesn't get out

The UPS holds the server and not the router. A script that tries once has used up its try. Something has to keep trying, or send it later with the time it happened.

### After an update of anything that only acts in an emergency, read what it would do

My UPS software replaced one switch with a list and wrote every row of it as "off". Signing in to the host still worked, so all my checks passed. Two real power cuts showed that nothing got shut down any more.

## Telegram

- A message over 4,096 characters is refused as a whole, and again at every retry. Cut the middle out and say so.
- Look at the answer to each message. `curl -s` hides a refusal, and with a plain `-d` an `&` in the text cuts it off.
- A message that timed out may have arrived. Retry when there was no connection, on a 429 and on a 5xx. After a timeout, send it at most once more, and say that it may be a repeat. The [outside watcher](../tools/outside-watcher) is written that way, because one message had come five times.
- One failed call isn't a broken path. Call it broken after a second one, some minutes later.
- The group's ID changes when it becomes a supergroup, for example when you make the bot an admin. The new one starts with `-100`.

## Grafana

### A rule whose query fails can say "ok"

With "error state" set to OK or Keep Last State it sends nothing at all. Set it to Error.

### A repeat interval is only checked at the next group interval

Repeat 15 minutes with a group interval of 5 comes out as 20. I use 14 to get 15.

### A webhook's extra headers are stored in plain text

Anybody who can read contact points sees them. A real secret goes in the Authorization field.

### The old endpoint for testing a contact point is gone in 13

It answers 410 and names its successor. The receivers API shows `lastNotifyAttempt` and `lastNotifyAttemptError` for each, which is a better proof anyway.

### Durations come back in another form

You send `150m` and read back `2h30m`. Compare them as times.

## Prometheus and exporters

### A label that starts with `__` stays if you set it in `metric_relabel_configs`

Those are only removed after target relabeling. End the chain with a `labeldrop`.

### An exporter that renames a label can empty a keep-list

windows_exporter 0.32 changed the label for a service from `name` to `service`. My rule kept services by `name`, so it dropped every one of them, with no error, and the scrape said `up`. Count the series after an exporter's upgrade.

### Check an exporter's labels against the app itself

One put the labels of the last record on a number that counted all of them. The sum was right, every filter was wrong.

### A Telegraf SNMP table needs `index_as_tag`

Without it, 48 processor threads shared one name and the graph showed a random one. And when you name the table's own `oid`, Telegraf looks for MIB files, and the whole input fails if there are none. List the columns with numeric OIDs.

### Telegraf's SNMPv3 session may not survive a restart of the agent

It went on asking in the old one for ten hours and got no answer. A restart of Telegraf fixed it.

### Telegraf's container runs as its own user

`chmod 600` on the config stops the next reload.

## Loki and Alloy

### Test a config by starting it, not only with the syntax check

Promtail's `-check-syntax` passed one that then refused to start. In a match selector, use double quotes and double every backslash.

### A syslog sender's name may be a label, not text in the line

My collector makes it one. `{hostname="fw"}` finds it, `|~ "fw"` doesn't.

### A search for a job's own log text also finds cron's line about that job

cron logs the command it runs, and the text stands in it. Add `!= "CMD ("`.

### Log queries go to `query_range`

The instant endpoint answers 400 in plain text for anything that isn't a metric query.

### With the delete API off, Loki logs an error for every query

Nothing is broken. Drop that one line in the collector.

### After the whole host starts, the first minutes arrive late and with one time

If the machine with Loki comes up last, everything the others logged until then gets the time of its arrival. For the order of events, read the machine's own journal.

### A log store collects passwords

An app that dumps its settings into its log, a stack trace with arguments, a debug level left on. Look for the traces with queries that count, never with ones that print the lines. Then mask them where they come in, for syslog as well.

## Uptime Kuma

- A push monitor has no "down" message until its time is up, and a weekly one counts as 0 % uptime most of the week. Give weekly ones a status page of their own.
- Check that a page says what it should, not only that it answers 200. Nextcloud's `status.php` answers 200 while it waits for a database upgrade.
- When you remove a machine, look for the push monitors it fed.
