---
title: "Library API v1 for download apps"
description: "The HTTP contract an app implements to become a CWA download source: info, search, requests and status."
---

Any app can become a download source in CWA by answering four HTTP calls. An admin adds it in [Settings → Integrations](/docs/settings/integrations/) with **Add Library API app**, then fills in **Name**, **Address** and **API key**. The app never calls CWA: it saves finished books into the ingest folder it shares with CWA, and CWA asks it how each request is going.

Building support into an app? Start at the [Library API page](/library-api/): it has an [OpenAPI file](/library-api/openapi.yaml), an [example server](/library-api/example_server.py) to copy and a [checker](/library-api/check.py) that calls your server the way CWA does. Version 1 is stable: changes only add optional fields.

## The basics

- **Address** is the app's base URL, for example `http://my-app:5000/api/library/v1`. CWA adds the paths below to it.
- Every call sends the key in the `X-API-Key` header. Answer `401` or `403` when it is wrong.
- Bodies are JSON both ways. Answer with a plain object, or wrap it as `{"success": true, "data": {...}}`. For errors, answer with a non-2xx status (or `"success": false`) and `{"error": "message", "code": "short_code"}`; CWA shows the message.
- CWA follows no redirects, waits 5 seconds to connect and 30 seconds for an answer, and reads at most 5 MB. It refuses link-local and cloud metadata addresses.
- Fields CWA doesn't know are ignored, so the app can send more.

## GET /info

Called by **Test connection**.

```json
{
  "name": "My app",
  "version": "1.2.0",
  "protocol": 1,
  "kinds": ["ebooks", "audiobooks"],
  "scopes": ["both", "title", "author"],
  "options": [
    {"key": "english_only", "label": "English only", "type": "bool", "default": true, "help": "Skip other languages"}
  ],
  "notice": "Shown to the admin beside the source",
  "ready": true,
  "detail": "Why the app isn't ready, if it isn't"
}
```

- `protocol` must be `1` (or left out).
- `kinds` defaults to `["ebooks"]`, `scopes` to `["both"]`. `scopes` says whether people can search by title, by author or both at once.
- `options` (up to 12, `bool` only) become switches in CWA's settings for this source. CWA sends their values with every search and request.

## POST /search

```json
{"query": "the left hand of darkness", "kind": "ebooks", "page": 1, "scope": "both", "options": {"english_only": true}}
```

Answer:

```json
{
  "items": [
    {
      "id": "abc123",
      "title": "The Left Hand of Darkness",
      "authors": ["Ursula K. Le Guin"],
      "series": {"name": "Hainish Cycle", "index": "4"},
      "formats": ["epub"],
      "size": "1.2 MB",
      "size_bytes": 1258291,
      "language": "en",
      "isbn": "9780441478125",
      "description": "Plain text",
      "badges": [{"label": "Best match", "tone": "accent"}],
      "stats": [{"label": "Availability", "value": "High"}],
      "requestable": true,
      "note": "Shown under the result"
    }
  ],
  "found": 42,
  "has_more": true
}
```

- `id` is required: 1 to 128 characters of letters, digits and `. _ : -`. Results without one are dropped.
- Everything else is optional. `tone` is `accent`, `muted` or `warning`. Up to 6 badges and 4 stats are shown.
- `requestable: false` shows the result but disables the request button; say why in `note`.

## POST /requests

Sent when someone requests a result (after an admin's OK, if requests need approval).

```json
{
  "id": "abc123",
  "kind": "ebooks",
  "client_ref": "unique id from CWA",
  "requested_by": "username",
  "title": "The Left Hand of Darkness",
  "authors": ["Ursula K. Le Guin"],
  "isbn": "9780441478125",
  "options": {"english_only": true}
}
```

Answer `200`, `201` or `202` with:

```json
{"remote_id": "your own id, optional", "duplicate": false, "message": "Optional text shown to the person"}
```

Keep `client_ref`: CWA asks about the request by it.

## GET /requests/{client_ref}

CWA polls each open request.

```json
{"state": "downloading", "progress": 0.4, "eta_seconds": 120, "error": null, "files": []}
```

| `state` | Shown in CWA as |
| --- | --- |
| `queued` | Queued |
| `downloading`, `paused` | Downloading |
| `transferring` | Transferring |
| `delivered`, `done` | Importing; CWA then looks for the book |
| `failed` | Failed, with `error` as the reason |

- `progress` runs from `0` to `1`. `error` beside another state is shown as a warning without stopping the request.
- Once the files are in the ingest folder, report `delivered` and list their file names in `files`. CWA matches the imported book by those names, otherwise by title and author.
- Answer `404` for a request the app no longer knows. Before delivery CWA marks it failed; after delivery that's fine.

## Saving the files

Point the app's download folder at CWA's ingest folder (`/cwa-book-ingest` in the container), or a folder below it. A book saved in a library's folder there goes to that library; see [Drop folders](/docs/security/libraries/#drop-folders). Write each file under a temporary name ending in `.part`, `.download` or `.temp` and rename it when complete; CWA skips those, so it never imports half a file.

## Get listed

Shipped support? [Tell us about your app](https://github.com/crocodilestick/Calibre-Web-Automated/issues/new?template=library-api-app.yml) and we'll add it to these docs.
