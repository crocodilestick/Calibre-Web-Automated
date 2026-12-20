# Security policy

## Reporting a vulnerability

Please don't open a public issue for a security problem.

Report it privately instead: go to the **Security** tab of this repository and click **Report a vulnerability**. Only the maintainers can see the report, and we can discuss and fix it there before anything is public.

Useful things to include:

- the version or image tag you're running
- what an attacker can do, and what they need first (an account, network access, admin rights)
- steps to reproduce, or a proof of concept

You should hear back within a week. Once a fix is released, the advisory is published and you're credited unless you'd rather not be.

## Supported versions

Only the latest release gets security fixes. 5.0 is the next release; there will be no further 4.x releases.

## Scope

In scope: the code in this repository and the official Docker image.

Out of scope: problems in Calibre, Calibre-Web upstream or other dependencies (please report those to their projects), and setups that expose the app to the internet without a reverse proxy and HTTPS.
