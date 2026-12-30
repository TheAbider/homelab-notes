# outside-watcher

A Cloudflare Worker that watches your house from outside and writes to a Telegram group.

Everything that raises an alarm in my house lives in my house. When the power or the internet goes, nothing in there can tell me. This can, and it fits into Cloudflare's free plan.

It does two things, every five minutes:

- It opens your public pages and says when one goes down and when it's back. When all of them are down at once, the message rings. Everything else is silent.
- It waits for check-ins. Your Grafana, a small server somewhere, a cron job: each one checks in with a key of its own, and the group hears when one goes quiet.

The answer to a check-in says whether the Worker itself still runs on time and whether it can still write to Telegram. So the senders watch the watcher.

## Set it up

You need a domain on Cloudflare, a Telegram bot that's in your group, and Node.

1. Change the two lists at the top of [worker.js](worker.js): your pages, and who checks in.
2. Make the store and put its ID into [wrangler.jsonc](wrangler.jsonc), along with your domain:

   ```sh
   npx wrangler kv namespace create outside-watcher
   ```

3. Make a key for every sender. The Worker only gets its SHA-256:

   ```sh
   key=$(openssl rand -hex 32)
   echo "Authorization: Bearer $key" > beat-header        # this file goes to the sender, readable by root only
   printf %s "$key" | sha256sum                           # this goes into BEAT_KEYS
   ```

4. Deploy it, then give it its secrets. Wrangler asks for each value, so it doesn't end up in your shell's history:

   ```sh
   npx wrangler deploy
   npx wrangler secret put TG_TOKEN      # from @BotFather
   npx wrangler secret put TG_CHAT       # the group's ID, it starts with -100
   npx wrangler secret put BEAT_KEYS     # {"vps-east": "<sha256>", "grafana": "<sha256>"}
   npx wrangler secret put TG_PING       # optional: your own Telegram user ID
   ```

The first run writes to the group which pages it checks and whom it expects. If nothing arrives within ten minutes, look at the Worker's log.

## Who can check in

**A server:** [checkin.sh](checkin.sh) from cron.

**Grafana:** a rule that always fires, labeled `watchdog=true`, and a webhook contact point to `https://beat.example.com/beat/grafana` with the key as its Bearer token, with a repeat interval of 14 minutes. The Worker only counts the webhook while that rule fires. If Grafana loses its data source, it goes quiet, which is the point.

## Limits

- It's one place outside. If Cloudflare is down, it's down too. Two of my senders have an alarm of their own for that.
- The free plan allows 1,000 writes a day to the store, for the whole account. This takes up to 144 for each sender and 144 for itself, so five senders fit.
- A message that Telegram answers too late may have arrived. It's sent once more, marked as perhaps a repeat, and then no more unless the house is dark.
- Bot Fight Mode can block your senders, and on the free plan you can't make an exception for one name. Test from the machine that checks in.

## For developers

`node worker.test.mjs` runs everything with a clock, a store and a Telegram of its own. `python3 worker.mutants.py -j 8` breaks it on purpose with [mutants](../mutants).
