---
title: Reverse proxy sign-in
description: Let Authelia, Authentik, Traefik ForwardAuth or Cloudflare Access sign people in with a trusted header.
---

When an authentication gateway sits in front of CWA, it can tell CWA who the user is with an HTTP header such as `Remote-User`. CWA signs that user in, and can create the account on first visit.

:::danger[Only behind the gateway]
Anyone who can reach CWA directly can set the header themselves and become any user. Use header sign-in only when every request goes through the gateway: CWA's port must not be reachable any other way.
:::

## Set it up

1. Make the gateway check users and pass the username in a header. With Authelia and nginx:

   ```nginx
   location / {
       auth_request /authelia;
       auth_request_set $user $upstream_http_remote_user;
       proxy_set_header Remote-User $user;
       proxy_pass http://cwa:8083;
   }
   ```

2. In **Settings → Sign-in → Reverse proxy**, turn on **Trust the proxy’s username header** and enter the header name (`Remote-User`).
3. Turn on **Create accounts for new names** if accounts should be made on first visit. They get the default permissions.
4. Save, then open CWA through the gateway.

The settings, under **Reverse proxy**:

- **Trust the proxy’s username header:** CWA signs in whoever the header names. Only turn this on if nobody can reach CWA without going through the proxy.
- **Header name:** the header your proxy puts the username in, such as `Remote-User`.
- **Create accounts for new names:** someone the proxy lets in who has no account here gets one, with the new user defaults.

## Cloudflare Access

With Cloudflare Access (Zero Trust) in front of CWA, set the header to `Cf-Access-Authenticated-User-Email`, then fill in **Team domain** (for example `https://yourteam.cloudflareaccess.com`) and **Application AUD tag** under Cloudflare Access in **Settings → Sign-in**. CWA then checks Cloudflare's signed token on every header login, so a forged header is refused even if someone reaches CWA directly. A wrong AUD tag refuses every header login, so keep an admin with a local password.

- **Team domain:** your Cloudflare Zero Trust address, such as `https://yourteam.cloudflareaccess.com`.
- **Application AUD tag:** the long code Cloudflare shows for this application. It proves a token was meant for CWA.

## E-readers and apps

Kobo sync, KOReader, Readest and OPDS apps can't pass through a login page. Exclude `/kobo`, `/kosync`, `/opds`, `/grimmory` (Readest) and `/api/sync` (the CWA plugin for KOReader) from the gateway's login rule; CWA checks their own credentials. With Cloudflare Access, KOReader can also bring [a service token](/docs/devices/koreader/#away-from-home-behind-cloudflare-access), and then needs no open address.

:::tip[CWA ignores the header on these paths]
On `/kobo`, `/kosync`, `/opds`, `/grimmory` and `/api/sync`, CWA doesn't sign anyone in from a username header unless Cloudflare Access signed it, so these apps always need their own credentials. Removing the header at the proxy on these paths does no harm and adds a second layer.
:::

In nginx, beside the block above:

```nginx
location ~ ^/(kobo|kosync|opds|grimmory|api/sync)(/|$) {
    proxy_set_header Remote-User "";
    proxy_pass http://cwa:8083;
}
```

## Signed out on every page?

With several proxies (Cloudflare Tunnel, then nginx, then CWA), set `TRUSTED_PROXY_COUNT` to the number of proxies. If it's too low, CWA sees a different address on each request, logs "Session protection triggered" and signs people out.
