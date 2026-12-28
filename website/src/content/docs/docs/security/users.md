---
title: Users and permissions
description: Create accounts, set what each person can do, and limit which books they see.
---

Every person gets their own account with their own shelves, reading status, Kobo and KOReader devices, and send addresses. Admins manage accounts in **Settings → Users**.

## Creating users

**Readers** in **Settings → Users** lists every account.

- **By hand:** **Settings → Users → Add user**. Set a username, email and password. Turn on **This is a child’s account** for a child and tick the [libraries](/docs/security/libraries/) they may see. The account's own page then opens for permissions.
- **Self sign-up:** turn on **Let anyone register** in **Settings → Sign-in → Registration**. New accounts get the default permissions.
- **From a sign-in provider:** with a generic OpenID Connect provider in [OAuth](/docs/security/oauth/), [LDAP](/docs/security/ldap/) or a [reverse proxy](/docs/security/reverse-proxy/), accounts are created on first sign-in. Google and GitHub never create accounts: the person signs in with their password once and links the login under **Profile → Linked accounts**.

New accounts, however they're made, start with the defaults from **Settings → View defaults → New user defaults**: permissions, sidebar, language and content restrictions.

## Permissions

**Permissions** in an account's settings say what that person may do.

| Permission | Lets the user |
| --- | --- |
| Administrator | Change every setting and manage users |
| Download books | Download books, and sync them to a Kobo or KOReader |
| Read in browser | Open books in the web reader |
| Upload books | Add books by upload |
| Edit metadata | Change metadata and covers |
| Delete books | Delete books |
| Edit public shelves | Change and reorder shelves everyone can see. Only the owner or an admin can make one private |
| Change own password | Set their own password |

## Account settings

Besides name, email and send addresses, an account has:

- **Kobo: sync only selected shelves:** the account's Kobo gets only books on shelves marked for sync, instead of its whole library.
- **Kobo: also sync public shelves:** adds other people's public shelves whose owner turned on **Sync to Kobo**.

## Limiting what someone sees

Under **Restrictions** in the account's settings:

- **Only show books tagged:** the account sees only books with at least one of these tags. The box suggests the tags your books have.
- **Hide books tagged:** books with any of these tags never show.

You can also restrict an account to certain languages or custom-column values. Restrictions apply everywhere: the library, search, OPDS, Kobo sync and magic shelves. For a child's account, or a library of each person's own, see [Libraries](/docs/security/libraries/).

## Bulk changes

Select several users in **Settings → Users** to change permissions or restrictions for all of them at once. The table sorts by any column.

## Account actions

**Account actions**, at the bottom of a user's page, hold **E-mail a new password**, **Reset Kobo sync** (the next sync sends their books again) and **Delete user**.

## Removing a user

Deleting a user also removes their library, shelves, reading status, downloads and Kobo sync state. Their books stay in CWA. This can't be undone.

## Locking down sign-in

**Settings → Sign-in → Security** holds session protection, rate limiting of sign-in attempts and the password policy (minimum length and required character types).
