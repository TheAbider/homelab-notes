# Apps

One Debian VM with Docker. All apps are in one compose file, about 50 containers.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="img/docker-phone-dark.svg">
  <source media="(max-width: 600px)" srcset="img/docker-phone.svg">
  <source media="(prefers-color-scheme: dark)" srcset="img/docker-dark.svg">
  <img alt="A browser asks for photos.lab.example.com and reaches Caddy, the reverse proxy, on the front network. Caddy passes it on to Photos, Cloud or Grafana. Photos and Cloud each share a back network with their own database, and nobody else is on it." src="img/docker.svg">
</picture>

## How it's put together

### One VM for all of them

One system to update and back up, one file that says what runs, and one graphics card that several containers can use. If an app isn't trusted, its container gets less, not its own VM.

### One compose file and one `.env`

The compose file is in git. The passwords are in `.env`, and `.gitignore` names it, so it never gets there. Moving an app or going back a version is one line and `docker compose up -d`.

### Everything goes in through one door

The house reaches the apps through the reverse proxy. It has the certificate, it sorts by name, and it's the one place where you can add a login in front of something. Close every port that doesn't have to be open, and remember that [Docker goes around UFW](../notes/docker.md#published-ports-skip-ufw-calls-from-containers-to-the-host-dont).

### A front network, and one back network for each app with a database

Containers on the same network can talk to each other, all of them, on every port. So a database shares a network with its app and with nobody else, and with `internal: true` it can't reach the internet either.

```yaml
services:
  photos:
    image: example/photos:4
    networks: [front, photos_back]
    depends_on: {photos_db: {condition: service_healthy}}
  photos_db:
    image: postgres:17
    environment: {POSTGRES_PASSWORD: "${PHOTOS_DB_PASSWORD:?}"}
    networks: [photos_back]
    healthcheck: {test: ["CMD-SHELL", "pg_isready -U postgres"], interval: 10s}
networks:
  front:
  photos_back: {internal: true}
```

### Apps that people outside use sit on another network

They get addresses of their own on the public VLAN (Docker calls that ipvlan or macvlan), so the firewall stands between them and the rest of the house. See [the way in from outside](from-outside.md).

### A container gets the folder it needs, not the whole share

And read-only if it never writes. What's mounted into it is what a break-in gets.

### Give every container a health check

"Running" says that a process exists. A health check says that it answers, and `depends_on` can wait for it.

## Waiting for the NAS

If a container starts before the share is there, it sees an empty folder, and some apps then think you've deleted everything. So Docker itself waits. Put an empty file `.this-is-the-nas` on the share, and this script on the Docker VM as `/usr/local/sbin/wait-for-nas`:

```sh
#!/bin/sh
# Docker's start waits here until the NAS's share is really there, 20 minutes at most.
folder=${1:-/mnt/nas/media}
tries=${2:-240}
while [ "$tries" -gt 0 ]; do
  timeout 10 test -e "$folder/.this-is-the-nas" && exit 0
  tries=$((tries - 1))
  sleep 5
done
echo "the share at $folder never came" >&2
exit 1
```

And in `/etc/systemd/system/docker.service.d/nas.conf`:

```ini
[Unit]
After=mnt-nas-media.mount

[Service]
ExecStartPre=/usr/local/sbin/wait-for-nas /mnt/nas/media
```

When it gives up, systemd starts Docker again two seconds later, and it waits again. If Docker should start without the NAS in the end, write `ExecStartPre=-/usr/local/sbin/wait-for-nas`, with the minus.

`After=` is for the way down: Docker stops before the share goes away, so no container hangs on it.

## Updates

### Most of them update themselves

[Watchtower](https://github.com/nickfedor/watchtower) looks for new images early in the morning. Use a tag that stays within a big version, `postgres:17` and not `latest`, for everything that keeps data. It also has [a few habits](../notes/docker.md#watchtower-the-nickfedor-fork) you should know before you trust it.

### What keeps data gets its own small script

It makes a copy of the database, updates, waits for the health check, asks the app whether it really works, and puts the old version back if it doesn't. More about that in [what runs by itself](by-itself.md).

### A database never gets a new big version by itself

That's a move with a dump and a restore, and it waits for me.

## Other ways

### A container or a small VM per app

On Proxmox VE many people give each app an LXC container. Each one has its own address, its own snapshots and its own backup, and one broken app doesn't touch the others. The price is that you keep twenty small systems up to date instead of one.

### Podman

The same images without a central service, and containers become systemd units ("quadlets"). Good if you like systemd. Most instructions out there are written for Docker's compose files.

### Kubernetes

For more than one server. On a single one it's a lot of parts that don't do anything for you.
