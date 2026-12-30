# grafana-silence

Silences Grafana's alerts for a planned restart, from the shell or from the script that does the restart.

```sh
python3 grafana_silence.py on 30 "restart of the NAS"
python3 grafana_silence.py show
python3 grafana_silence.py off
```

A silence ends by itself after the minutes you gave it, 240 at most. It covers every alert except those with the label `watchdog=true`, so a [watcher outside](../outside-watcher) keeps hearing from Grafana. `off` only ends silences that this script made.

## Set it up

It needs a token, and makes its own once. Type your Grafana password after the first line:

```sh
read -rs P
printf '%s\n' "$P" | python3 grafana_silence.py --user admin mint --apply; unset P
```

That creates a service account named `silences` with the role Editor, because Grafana lets no lesser role write silences. The token goes into `~/.grafana-silence.token`, readable by you alone, and is never shown. If Grafana isn't at `http://127.0.0.1:3000`, set `GRAFANA_URL`.

## Limits

- An Editor can do more than write silences. Treat the token file like a password.
- I use it with Grafana 13 and its own alerting, not with a separate Alertmanager.

## For developers

`python3 grafana_silence.test.py` runs it on Linux against a made-up Grafana. `python3 grafana_silence.mutants.py -j 8` breaks it on purpose with [mutants](../mutants).
