# Contributing to Calibre-Web Automated

Thanks for helping. This page says where each kind of contribution goes, so it reaches the right place and gets an answer.

## Where things go

| You want to... | Go to |
| --- | --- |
| Ask a setup or usage question | [Discussions, Q&A](https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/q-a) |
| Suggest a feature | [Discussions, Ideas](https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/ideas) |
| Report a bug | [Bug report form](https://github.com/crocodilestick/Calibre-Web-Automated/issues/new/choose) |
| Fix a bug or build a feature | [Set up](#set-up), then a [pull request](#pull-requests) |
| Report a security problem | [A private report](https://github.com/crocodilestick/Calibre-Web-Automated/security/policy), never a public issue |
| Translate | [Hosted Weblate](https://hosted.weblate.org/projects/calibre-web-automated/) |
| Chat | [Discord](https://discord.gg/EjgSeek94R) |

## Reporting a bug

1. Update to the latest release and check the bug still happens.
2. Search open **and closed** issues; add your details to an existing one instead of opening a duplicate.
3. Use the bug form. Include your version, how you run CWA, where the library is stored, steps to reproduce and logs (`docker logs <container>`, or **Settings → Logs**, with secrets removed).

Reports without a version or steps are labelled `status: needs-info` and close automatically if nobody replies.

## Suggesting a feature

Start in [Ideas](https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/ideas). Upvotes show what people want. When a maintainer accepts an idea it becomes an issue labelled `status: accepted`.

## CWA 5.0 is a new code base in many places

If you worked on 4.x, these are the changes that matter most:

- **The interface is a new app** in `frontend/` (SvelteKit, Svelte 5, Tailwind 4). The old pages, their templates and their CSS are gone, so changes to them can't be merged.
- **The app talks to the server through `/api/v1`**, in `cps/api/`.
- **CWA runs several web processes and one job worker.** A Python supervisor starts them; the s6 services are only a fallback.
- **There is a test suite**, and it runs on every pull request that changes code.
- **The docs are in `website/`.** The old GitHub wiki is retired.

An open pull request or branch for 4.x needs to be redone on the current `main`. If you aren't sure whether it's still needed, ask in it before you start.

## Set up

With Docker installed, this runs the app with live reload on a sample library of 54 books:

```sh
docker compose -f dev/ui-demo/docker-compose.yml up
```

Open `http://localhost:5173` and sign in as `admin` / `admin123`. Changes to `frontend/src` and `cps` show up by themselves.

Then read:

1. [Develop and build](https://calibre-web-automated.org/docs/contribute/develop/): the full container for import and conversion work, and the checks to run.
2. [How CWA is built](https://calibre-web-automated.org/docs/contribute/architecture/): where the code is, the rules for new code, and steps for adding a page, a route, a setting or a job.

Looking for something to start with? Pick an issue labelled [`status: accepted`](https://github.com/crocodilestick/Calibre-Web-Automated/issues?q=is%3Aissue+is%3Aopen+label%3A%22status%3A+accepted%22) or [`status: confirmed`](https://github.com/crocodilestick/Calibre-Web-Automated/issues?q=is%3Aissue+is%3Aopen+label%3A%22status%3A+confirmed%22) and say in it that you're on it.

## Pull requests

- **Talk first for anything big.** For changes over about 50 lines, new features or new dependencies, comment on the issue or idea before you start, so your work is not wasted.
- **One change per PR.** Unrelated fixes go in separate PRs; they are reviewed and merged faster.
- **Link the issue** with `Fixes #123` in the description.
- **Branch from `main`** and open the pull request against `main`.
- **Test it** and say how. The sample library is enough for the web app and the API. Changes to import, conversion, book files or startup need the [full container](https://calibre-web-automated.org/docs/contribute/develop/#run-the-full-container).
- **Add a test** for a bug you fix or a feature you add. [`tests/README.md`](tests/README.md) shows how.
- **Screenshots** for any UI change, before and after, on a phone-sized screen too.
- **Update the docs** in `website/src/content/docs/docs/` when you add or change a setting or feature. A new setting without a line there fails the checks.
- **No translation changes** in code PRs. Translations go through Weblate.
- **AI-assisted code is fine** as long as you have read, understood and tested every line. Tick the box in the PR template.
- Keep the PR up to date with `main`. PRs waiting on the author for a long time are marked stale and closed; you can always reopen.

## Translations

Translations are managed on **[Hosted Weblate](https://hosted.weblate.org/projects/calibre-web-automated/)**. Sign in, pick your language and translate in the browser; Weblate checks placeholders for you and sends the work to this repository as a pull request.

[![Translation status](https://hosted.weblate.org/widget/calibre-web-automated/svg-badge.svg)](https://hosted.weblate.org/projects/calibre-web-automated/)

Please don't open pull requests that edit `.po` files directly; they conflict with Weblate and are closed automatically with a link back here. Missing your language? Use "Start new translation" on Weblate.

## Metadata providers

New metadata sources (a bookshop, a national library, a regional site) go to the **community provider repo**, [cwa-metadata-providers](https://github.com/crocodilestick/cwa-metadata-providers), not to this repository. Admins install them from Settings > Metadata > Community providers, so a provider only runs on servers that want it.

[Write a metadata provider](https://calibre-web-automated.org/docs/contribute/providers/) has the rules and shows how to try one on your own server.

## What to expect

- New issues are triaged within **7 days**: labelled, answered, or asked for more information.
- Pull requests get a first response within **14 days**.
- Issues and PRs with no activity are marked `stale` and closed two weeks later unless someone replies. The stale message asks a question (usually "does this still happen on the latest release?"); answering it keeps the item open.
- Fixes are labelled `status: fixed-in-dev` when merged and closed when they ship in a release.

## Community rules

Issues, PRs and Discussions are for Calibre-Web-Automated. Please don't advertise other projects, forks or services in them. Comments that do will be hidden or removed.

## Labels

Labels are grouped by prefix: type (`bug`, `feature`, ...), `area:`, `status:` and `priority:`. The full list with descriptions is in [`.github/labels.yml`](.github/labels.yml).
