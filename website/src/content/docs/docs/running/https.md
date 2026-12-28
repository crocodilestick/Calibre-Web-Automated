---
title: "HTTPS, reverse proxies and tunnels"
description: "Put CWA behind nginx, Caddy or a Cloudflare Tunnel so it is served over HTTPS, and what HTTPS turns on."
---

CWA serves plain HTTP on port 8083. That is fine on a home network, but a few things only work over HTTPS:

- **Installing the app** on Android and desktop: Chrome only offers **Install app** over HTTPS. See [Install the app](/docs/start/install-app/).
- **Google sign-in:** Google accepts only `https://` redirect addresses (and `localhost`). See [OAuth](/docs/security/oauth/#google).
- **Keep screen awake** in the web reader: browsers allow it only over HTTPS.
- Anything you reach from outside your home, where passwords would otherwise travel in the clear.

The usual way is a reverse proxy or a tunnel that handles the certificate and passes requests to CWA. CWA can also serve HTTPS itself with a **Certificate** and **Private key** in [Settings → Server](/docs/settings/server/), but a proxy is easier to keep renewed.

## What every setup needs

- **Pass the original address on.** The proxy must send `Host` and `X-Forwarded-Proto`, so CWA builds links (Kobo, OPDS, sign-in callbacks) with your public `https://` address.
- **Count your proxies.** Set `TRUSTED_PROXY_COUNT` to the number of proxies in front of CWA: `1` for one nginx, Caddy or Cloudflare Tunnel, `2` for Cloudflare Tunnel plus nginx. Too low and you can be signed out on every click; see [Troubleshooting](/docs/running/troubleshooting/).
- **Allow big uploads and long requests.** Books can be large, and a Kobo's first sync sends a long answer. Raise the body size limit and the read timeout.
- **Let e-readers through.** If the proxy asks people to sign in (Authelia, Authentik, Cloudflare Access), exclude `/kobo`, `/kosync`, `/opds`, `/grimmory` (Readest) and `/api/sync` (the CWA plugin for KOReader): e-readers can't pass a login page, and CWA checks their own credentials. KOReader can stay behind Cloudflare Access with [a service token](/docs/devices/koreader/#away-from-home-behind-cloudflare-access). If CWA also trusts a username header, read [this warning](/docs/security/reverse-proxy/#e-readers-and-apps) first.

Behind a proxy on port 443, leave **Port for download links** in Settings → Kobo as it is.

## nginx

```nginx
server {
    listen 443 ssl;
    server_name books.example.com;
    # ssl_certificate and ssl_certificate_key as usual

    client_max_body_size 500m;

    location / {
        proxy_pass http://127.0.0.1:8083;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;
        proxy_buffer_size 32k;
        proxy_buffers 8 32k;
        proxy_busy_buffers_size 64k;
    }
}
```

## Caddy

Caddy gets a certificate by itself and sends the forwarded headers:

```
books.example.com {
    reverse_proxy 127.0.0.1:8083
}
```

## Under a path

To serve CWA at an address such as `https://example.com/cwa/`, send the path in the `X-Script-Name` header. In nginx, use this `location` in the block above in place of `location /`, with the same `proxy_` lines and one more:

```nginx
    location /cwa/ {
        proxy_pass http://127.0.0.1:8083;
        proxy_set_header X-Script-Name /cwa;
        # and the other proxy_ lines from above
    }
```

## Cloudflare Tunnel

Run `cloudflared` next to CWA and add a public hostname that points to `http://calibre-web-automated:8083` (the container name, or the host and port where CWA runs). Cloudflare handles the certificate, and nothing needs to be opened on your router. Keep `TRUSTED_PROXY_COUNT=1`, or `2` if the tunnel goes to another proxy first.

Cloudflare's free plan limits uploads to 100 MB per request, so very large files are better dropped into the ingest folder. To have Cloudflare Access sign people in to CWA too, see [Reverse proxy sign-in](/docs/security/reverse-proxy/#cloudflare-access).

## Same name at home

If a DNS server at home points your public name straight at a local proxy, requests from home skip the tunnel. That proxy then needs its own route to CWA and its own certificate for the name.

## Sign-in through the proxy

- **Login type OAuth means HTTPS for everyone.** Sign-in then only works at an `https://` address, also with a password; the plain `http://` address on your home network shows a message instead of the form. Kobo sync, KOReader and OPDS apps sign in with their own credentials.

- **OAuth** (Google, GitHub, OpenID Connect): register the `https://` address with the provider. If CWA still builds the callback with the wrong address, set **Redirect host** in Settings → Sign-in. See [OAuth](/docs/security/oauth/).
- **Header sign-in** from the proxy: see [Reverse proxy sign-in](/docs/security/reverse-proxy/).
