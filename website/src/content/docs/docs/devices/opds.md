---
title: OPDS catalog
description: Browse and download your library from KOReader, Moon+ Reader, Librera, Panels, Thorium and other OPDS apps.
---

OPDS is a standard catalog format that many reading apps can browse. Point an app at CWA's catalog to search your library and download books straight into the app.

## The address

```
https://books.example.com/opds
```

Sign in with your CWA username and either your password or a [sync password](/docs/devices/koreader/). A sync password per device lets you cut off one device without changing your password.

## What's in the catalog

The catalog opens with what you're reading, recently added books, your shelves and magic shelves, then authors, series, tags, publishers, languages, formats, ratings, and the top rated, hot and discover lists. Search works from apps that support it, including by ISBN. Books carry their series and number, so apps that understand series group them. Choose which entries come first, and in what order, under **Display → OPDS catalog** in [your profile](/docs/use/profile/#display).

If everyone has their own [library](/docs/security/libraries/), the catalog shows yours. A child's also has the shared libraries ticked for it.

## Apps that work

| App | Platform |
| --- | --- |
| KOReader | Kobo, Kindle, PocketBook, Android, Linux |
| Moon+ Reader | Android |
| Librera | Android |
| Panels, Chunky | iPad, iPhone (comics) |
| Thorium | Windows, macOS, Linux |
| Readest | All platforms |

KOReader can also download books from a shelf by itself: see [Send books to KOReader by themselves](/docs/devices/koreader/#send-books-to-koreader-by-themselves).

## Behind a login gateway

Behind a login gateway, let `/opds` through, because apps can't fill in a login page: see [Reverse proxy sign-in](/docs/security/reverse-proxy/#e-readers-and-apps).

The catalog always asks for a password, also when **Trust the proxy’s username header** is on: with `/opds` let through, anyone could send that header. People who sign in only through the gateway and have no CWA password can make a [sync password](/docs/devices/koreader/). The exception is Cloudflare Access with **Team domain** and **Application AUD tag** filled in: its header is signed, so CWA accepts it here too. KOReader sync follows the same rule.
