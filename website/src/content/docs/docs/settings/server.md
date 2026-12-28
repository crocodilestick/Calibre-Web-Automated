---
title: "Server"
description: "Settings → Server: restart or shut down, import LDAP users, see which optional features are available and which versions run."
---

## Library

Shows where the Calibre library is.

## Server

Restart to apply settings that need it.

- **Restart:** applies settings that need a restart. The page reloads when CWA is back.
- **Shut down:** stops CWA. It stays offline until the container (or service) is started again.

## Address and HTTPS

- **Certificate:** the certificate file, only when CWA serves HTTPS itself, without a reverse proxy. Use the full chain, such as `fullchain.pem`.
- **Private key:** the key file that belongs to the certificate. Leave both empty behind a reverse proxy.
- **Sites CWA's pages may load from:** hosts the browser may fetch scripts, fonts or styles from, if you add your own.

The port is shown here and set with `CWA_PORT_OVERRIDE`. Saving a change restarts CWA.

## Calibre

On a pip install, **Install Calibre** downloads Calibre and kepubify (see [Install without Docker](/docs/start/pip/#calibre)). CWA uses them as soon as they're in place. The Docker image always has both.

## LDAP users

Creates accounts for every member of the configured LDAP group; names that already exist are skipped. See [LDAP](/docs/security/ldap/).

## Features

Optional components, struck through when this install doesn't have them: Google Drive, Gmail, LDAP, OAuth and RAR (for CBR comics). The Docker image has all of them.

## Versions

CWA, Calibre and Kepubify versions, plus the Python packages and runtime. Include these in bug reports.
