---
title: Install on your phone
description: Add CWA to your home screen so it opens like an app.
---

The web app can be installed to a phone, tablet or computer. It then opens in its own window with the CWA icon, without browser bars. There's nothing to download from an app store.

## iPhone and iPad

1. Open CWA in **Safari** and sign in.
2. Tap **Share**, then **Add to Home Screen**.
3. Tap **Add**.

## Android

1. Open CWA in **Chrome** and sign in.
2. Open the **⋮** menu and choose **Install app** (on some phones, **Add to Home screen**).

## Desktop

In Chrome or Edge, use the install icon at the right of the address bar.

:::note[HTTPS needed on Android and desktop]
Chrome only offers **Install app** when CWA is served over HTTPS, for example behind a [reverse proxy or tunnel](/docs/running/https/). Over plain `http://` on your home network you can still add a shortcut; iPhone's **Add to Home Screen** works either way. Installing works behind Cloudflare Access and other login gateways too; when the gateway's session ends, the app shows **Can't reach the library**, and **Try again** leads to the gateway's sign-in.
:::

## What to expect

- The window's colour follows your theme, and the reader's page colour while you read.
- You need a connection to your server; the app doesn't work offline.
- CWA behind a path prefix (such as `/cwa/`) installs fine.
