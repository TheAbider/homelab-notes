# adguard-lists

Keeps the blocklists, allowlists and custom rules of AdGuard Home in one file, puts them on each server, and checks that they really block.

[blocklists.json](blocklists.json) is the set I use, with a reason beside every list. Change it to yours. Then, on the server:

```sh
sudo python3 agh_lists.py --check    # what differs, changes nothing
sudo python3 agh_lists.py --apply
```

After the change it asks the server for one domain per blocklist that only this list blocks, for one that each allowlist should let through, and for the domains of your own allow rules. If an answer is wrong, or a list didn't download, the old settings come back. DNS is gone for a second or two.

Rules for one server only go into `/etc/agh-lists/local-rules` there, one per line.

## Limits

- It needs Python 3 and `dig`, and AdGuard Home in `/opt/AdGuardHome` with its usual service. If AdGuard Home listens on all addresses, add `--listen` and one of them.
- It writes four parts of `AdGuardHome.yaml`: the two kinds of lists, the custom rules, and how often lists are refreshed. Lists you've added on the web page and not in the file are taken out.
- It reads `AdGuardHome.yaml` the way AdGuard Home writes it, indented by two spaces. If you've formatted yours differently, change any setting on the web page first. AdGuard Home then writes the file anew.
- It's for lists with rules like `||example.com^`. A list made only of rules with a modifier gets a note that it couldn't be tested. So does one whose domains are all on your other lists, and you can probably do without that one.
- While the [updater](../adguard-updater) runs, it changes nothing and says so. Both stop and start AdGuard Home, so they take turns.
- It expects blocked names to be answered with 0.0.0.0, which is AdGuard Home's default.
- Large lists need memory. AdGuard Home takes 750 MB here with these five.

## For developers

`python3 agh_lists.test.py` runs it on Linux against a made-up AdGuard Home. `python3 agh_lists.mutants.py -j 8` breaks it on purpose with [mutants](../mutants).
