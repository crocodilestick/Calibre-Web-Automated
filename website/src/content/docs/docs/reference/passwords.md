---
title: Resetting passwords
description: Reset a forgotten admin or user password from the command line, the web app or by email.
---

## Forgotten admin password

**Docker:** run this on the host, with your container name and the new password:

```sh
docker exec -it calibre-web-automated \
  python3 /app/calibre-web-automated/cps.py -p /config/app.db -s 'admin:New-Passw0rd'
```

**pip install:** with the `cwa` command from [the install guide](/docs/start/pip/#install):

```sh
cwa password 'admin:New-Passw0rd'
```

Replace `admin` with any username to reset that user instead.

The new password has to meet the password rules, or the command answers "Password doesn't comply with password validation rules" and changes nothing. By default that means at least 8 characters with a lowercase letter, an uppercase letter, a number and a symbol. Keep the single quotes, so the shell leaves symbols alone.

## A user forgot their password

- **By email:** the user presses **Forgot password** on the sign-in page and gets a temporary password by email. Needs a working mail server (**Settings → Email server**). The page doesn't reveal whether a username exists.
- **By an admin:** in **Settings → Users**, open the user and set a new password, or send them a reset email.

## Sync passwords

KOReader and Readest sign in with a sync password, not the account password. Lost one? Remove that device in **Settings → KOReader → Your devices** and add it again to get a new one. See [KOReader and Readest](/docs/devices/koreader/).
