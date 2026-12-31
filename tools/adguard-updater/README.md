# adguard-updater

Updates AdGuard Home once a week and puts the old version back if the new one doesn't behave. It's for an AdGuard Home that lives in `/opt/AdGuardHome` on Debian or Ubuntu, the way its own install script does it.

AdGuard Home has an updater, but it doesn't check a signature, doesn't look whether DNS still works, and doesn't go back by itself. If the only DNS server in the house stops at night, the first you hear of it is that "the internet is down".

What a run does:

1. It looks at the newest release. If that one is less than a week old, it waits. A new series (1.1 after 1.0) waits for you, and you hear about it once.
2. It checks the file: SHA-256, AdGuard's signature, the version inside, and whether the new program accepts your settings.
3. It asks your server a few names and remembers the answers: a normal one, one with a broken signature, an ad domain, and names of your own.
4. It saves the program, the settings and the data, then swaps. DNS is gone for a few seconds.
5. It asks again. If the new version doesn't start, restarts, or answers anything differently, the old one comes back, with the old settings.

A version that didn't start is skipped from then on. One that only answered differently gets a second chance a week later. A power cut in the middle of the swap is sorted out at the next boot.

## Set it up

As root, from this folder. The address is the one your AdGuard Home listens on, and the names are ones it rewrites for you:

```sh
./install.sh 192.0.2.53 'Tue *-*-* 11:20:00' 7 'nas.home.example.com grafana.home.example.com'
```

It installs a timer and finishes with a dry run. With two servers, give each its own day, and the more important one a longer wait.

| Command | What it does |
|---|---|
| `agh-autoupdate --check` | says what it would do, and whether the installed program is AdGuard's signed one |
| `agh-autoupdate --to v1.1.0` | takes this release, also when it starts a new series or came out today |
| `journalctl -u agh-autoupdate` | what it did |

To hear about it, put `TELEGRAM_BOT_TOKEN=` and `TELEGRAM_CHAT_ID=` into `/etc/agh-autoupdate/telegram.env`, or the address of an Uptime Kuma push monitor into `/etc/agh-autoupdate/kuma.url`. Both readable by root only.

## Limits

- It needs GitHub.
- For the ad domain it asks for `adnxs.com`. If your lists don't block that one, set `BLOCK_CANARY` in `/etc/default/agh-autoupdate` to one they do.
- `--check-config` doesn't catch everything. A rewrite that a new version refuses only shows when it starts. That's what step 5 is for.
- The way back keeps one version: the program, the settings, and a copy of `data/` without the query log. The script itself only puts back the first two. The copy is made while AdGuard Home runs, so its newest statistics may be missing.
- An older version may not read settings that a newer one has rewritten. So don't put back the program alone, always both.

## For developers

`python3 agh_autoupdate.test.py` runs the whole script on Linux with made-up releases, a made-up DNS server and no network, in about two minutes. `python3 agh_autoupdate.mutants.py -j 8` breaks it on purpose with [mutants](../mutants).
