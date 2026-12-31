# The way in from outside

A VPN for me, a tunnel for the few apps other people use, and nothing else.

```mermaid
---
config:
  look: classic
  theme: base
  htmlLabels: false
  flowchart: {wrappingWidth: 900, padding: 16, diagramPadding: 10, nodeSpacing: 30, rankSpacing: 42}
  themeVariables: {primaryColor: "#1b2733", primaryTextColor: "#e6edf3", primaryBorderColor: "#3fb68b", lineColor: "#7d8794", clusterBkg: "#8b949e1f", clusterBorder: "#8b949e80", titleColor: "#737d88", edgeLabelBackground: "#303a46"}
  themeCSS: ".node rect, .cluster rect {rx: 8px; ry: 8px} .edgeLabel rect, .edgeLabel .background {opacity: 1; fill: #303a46; rx: 5px} .edgeLabel text, .edgeLabel tspan {fill: #e6edf3; font-size: 14px} .cluster-label text, .cluster-label tspan {font-weight: 600}"
---
flowchart TB
  me["You, anywhere"] -->|"VPN"| dns["The DNS servers,<br/>which route it"]
  dns --> admin["What you<br/>may reach"]
  friends["Family and friends,<br/>in a browser"] --> cf["Cloudflare"]
  cf ---|"tunnel, opened<br/>from inside"| tun["cloudflared,<br/>on the public network"]
  tun --> app["The app"]
  app -.-|"blocked by<br/>the firewall"| house["The rest<br/>of the house"]
  house ~~~ room[" "]
  style room fill:none,stroke:none
```

## Who needs what

| Who | What for | The way |
|---|---|---|
| only you | everything, and above all the admin pages | VPN |
| family and friends | a web page with a login | a tunnel |
| people who play or watch with you | things that aren't web pages | a port forward to a network of its own |

### Ask first whether it has to be reachable at all

Nothing beats an app that nobody outside can see. Most of mine are only there for whoever is at home or on the VPN.

## The VPN

### Tailscale needs no open port and works from anywhere

Both sides connect to the outside and find each other. A phone in a hotel gets in without me changing anything at home.

### Let two machines carry the routes into the house

A "subnet router" passes the VPN's traffic on to the networks at home, so not every device needs the program. Both DNS servers do it here. They're small, they're always on, and when one restarts the other takes over.

### Write down who may reach what

The VPN's own rules say that a phone reaches the apps and a laptop the admin pages. When a phone gets lost, only what it could reach is at risk.

## The tunnel

### A small container opens a connection to Cloudflare, and visitors come in through that

No port is open at home and your address stays unknown. The container sits on the public network with the apps it serves, because [it can reach whatever its network can reach](../notes/web-and-cloudflare.md#cloudflared-can-reach-whatever-its-container-can-reach).

### It isn't free of strings

Cloudflare ends the encryption, so it can read what goes through. An upload can be [at most 100 MB](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/4xx-client-error/error-413/) on the free plan, unless the app sends big files in pieces. And have a look at their terms before you send a lot of video through it.

## What to ask of anything public

- It sits on a network that can't start a connection into the house.
- It has a second factor for the login, at least for whoever may change things.
- It never is an admin page. Not even with a good password.
- It updates itself, because it's the first thing that gets attacked.
- It has its own database user, its own folder, and nothing else mounted.
- Something counts wrong passwords and slows down whoever guesses.

## Other ways

### WireGuard on the firewall

pfSense and OPNsense both have it. It needs one open UDP port, which doesn't answer anybody without the right key, so nobody sees it from outside. There's no company in between. You hand out the keys yourself, and it doesn't work if your provider gives you no address of your own.

### Your own server for Tailscale's apps

[Headscale](https://github.com/juanfont/headscale) does the part that isn't open source. It has to run somewhere that's reachable when your house isn't.

### A small rented server as the front door

It has a public address, a reverse proxy, and a WireGuard connection to your public network. It does the same as the tunnel, nobody reads along, uploads have no limit, and it's one more machine to look after.
