---
title: "Sign-in"
description: "Settings → Sign-in: how people get in, who may register, and password and session rules."
---

## Ways to sign in

- **Sign-in:** who checks the password.
  - **Login type:** Standard (accounts in CWA), [LDAP](/docs/security/ldap/) or [OAuth](/docs/security/oauth/).
- **On the sign-in page:** what people see there besides the login type.
  - **Sign in from another device** shows a code to approve on a device that is already signed in. Handy on e-readers.
  - **Hide username and password** leaves only the other ways in. Check that an administrator can sign in that way first.
- **Reverse proxy:** trust the username header of a proxy that already signed people in. See [Reverse proxy sign-in](/docs/security/reverse-proxy/).

## Registration

- **Let anyone register** adds a registration link to the sign-in page. The password arrives by email, so set up the [email server](/docs/settings/email/) first.
- **Use the email address as the username:** people who register sign in with their email address and don't pick a name.
## Guests

- **Browse without signing in** lets visitors in as the Guest account. Set what it may see in **Settings → Users**.

## Allowed and denied domains

Two lists decide who may register while **Let anyone register** is on:

- **Allowed domains:** only addresses matching one of these may register.
- **Denied domains:** addresses matching one of these may not, even if allowed above.

Enter a domain such as `example.com`, or use `*` and `?` as wildcards (`*.example.org`).

## Security

### Password rules

What a new password must look like. Existing passwords keep working.

| Setting | What it does |
|---|---|
| Check new passwords | Turns the rules below on |
| Shortest password | The fewest characters allowed, from 1 to 40 |
| A lowercase letter, An uppercase letter, A number, A symbol | What a new password must contain. Pick any |
| A letter in any script | For Chinese, Japanese and other scripts without upper and lower case |

### Failed sign-ins

Makes someone wait after too many wrong passwords.

- **Limit failed sign-ins:** turns the wait on. Without it, passwords can be guessed as fast as the server answers.
- **Storage address:** only for keeping count on a server such as Redis, for example `redis://my-redis:6379`.
- **Storage options:** extra options for that server. Most setups need none.

### Sessions

How closely CWA watches a signed-in session.

- **Session protection:** **Basic** keeps people signed in when their network or browser changes; **Strong** asks them to sign in again.

Changes to failed sign-ins and session protection restart CWA.
