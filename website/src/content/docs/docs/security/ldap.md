---
title: LDAP
description: Check passwords against Active Directory, OpenLDAP, FreeIPA or LLDAP.
---

With LDAP sign-in, CWA checks usernames and passwords against your directory server. Accounts are created on first sign-in with the default permissions.

:::note[Docker and pip]
LDAP support is in the Docker image. pip installs need the `ldap` extra: see [Install without Docker](/docs/start/pip/).
:::

## Set it up

1. Open **Settings → Sign-in** and choose **LDAP**.
2. Fill in the server details (table below).
3. Press **Save sign-in**, then **Test LDAP connection**. The test binds with the saved service account and searches for users, so save first.
4. Sign out and sign in with a directory account.

| Setting | Example | Notes |
| --- | --- | --- |
| Server host or IP | `ldap.example.com` | Port 389 for plain or StartTLS, 636 for SSL |
| Encryption | None, TLS or SSL | Use TLS or SSL if the traffic leaves a trusted network |
| Authentication | Simple | **Simple** signs in to the directory with the service account and its password; **Unauthenticated** uses the account without a password; **Anonymous** uses neither |
| Service account | `cn=cwa,ou=services,dc=example,dc=com` | Used to search for users |
| Base DN | `dc=example,dc=com` | Where searches start |
| User object filter | `(uid=%s)` | `%s` is replaced by the username |
| Member user filter | | Leave blank to skip; set it to allow only members of a group |
| CA certificate, certificate, key | `/config/ldap/ca.pem` | Paths inside the container, for SSL/TLS |

## Filters for common servers

| Server | User object filter |
| --- | --- |
| Active Directory | `(&(objectClass=user)(sAMAccountName=%s))` |
| OpenLDAP | `(uid=%s)` |
| FreeIPA | `(&(objectClass=person)(uid=%s))` |
| LLDAP | `(&(objectClass=person)(uid=%s))` with base DN `ou=people,dc=example,dc=com` |

## If it doesn't work

- **Test fails to bind:** check the service account's full DN and password, and that the port matches the encryption.
- **Bind works but nobody can sign in:** the user object filter or base DN doesn't match your users. Try the filter with `ldapsearch`.
- **Certificate errors:** mount the CA certificate into the container and set its path.

Keep one admin with a local password while you test, so a wrong setting can't lock you out.
