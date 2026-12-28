---
title: Write a metadata provider
description: Add a metadata source for a bookshop, national library or regional site to the community catalogue.
---

New metadata sources go in the community repo, [cwa-metadata-providers](https://github.com/crocodilestick/cwa-metadata-providers), not in CWA itself. Admins install them from **Settings → Metadata → Community providers**, so a provider only runs on servers that want it.

## What a provider is

One folder under `providers/<id>/`:

```
providers/bokkilden/
  provider.py        # one Metadata subclass
  meta.json          # name, description, languages, regions, author, version
  test_provider.py   # runs against recorded responses, no network
  fixtures/          # the recorded responses
```

## Rules

1. **One file.** `provider.py` subclasses `cps.services.Metadata.Metadata`, sets `__name__` and a unique `__id__` equal to the folder name, and implements `search(query, generic_cover, locale)` returning a list of `MetaRecord`.
2. **Only libraries CWA already ships:** the standard library, `requests`, `lxml`, `beautifulsoup4`, `dateutil`.
3. **Be polite to the site:** timeouts on every request, a few requests per search at most, and respect the site's terms.
4. **A recorded-response test** that replays saved responses from `fixtures/`, so CI never hits the site.
5. **You maintain it.** If the site changes and the provider breaks, it's marked broken in the index until someone fixes it.

`providers/example/` in the repo is a minimal provider with a test to copy.

## Try it before it's listed

Put `provider.py` in `/config/metadata_providers/` (or the folder in `CWA_METADATA_PROVIDERS_DIR`) and reload the Metadata settings page. It appears with the other providers.

## Getting it listed

Open a pull request on the community repo. CI runs your test and rebuilds `index.json`, which pins your file by commit and checksum.
