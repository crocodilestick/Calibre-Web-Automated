# Contributing to Calibre-Web Automated

Thanks for helping. This page says where each kind of contribution goes, so it reaches the right place and gets an answer.

## Where things go

| You want to... | Go to |
| --- | --- |
| Ask a setup or usage question | [Discussions, Q&A](https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/q-a) |
| Suggest a feature | [Discussions, Ideas](https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/ideas) |
| Report a bug | [Bug report form](https://github.com/crocodilestick/Calibre-Web-Automated/issues/new/choose) |
| Fix a bug or build a feature | A pull request (read below first) |
| Translate | [Hosted Weblate](https://hosted.weblate.org/projects/calibre-web-automated/) |
| Chat | [Discord](https://discord.gg/EjgSeek94R) |

## Reporting a bug

1. Update to the latest release and check the bug still happens.
2. Search open **and closed** issues; add your details to an existing one instead of opening a duplicate.
3. Use the bug form. Include your version, how you run CWA, where the library is stored, steps to reproduce and logs (`docker logs <container>` and `/config/calibre-web.log`, with secrets removed).

Reports without a version or steps are labelled `status: needs-info` and close automatically if nobody replies.

## Suggesting a feature

Start in [Ideas](https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/ideas). Upvotes show what people want. When a maintainer accepts an idea it becomes an issue labelled `status: accepted`.

## Pull requests

- **Talk first for anything big.** For changes over about 50 lines, new features or new dependencies, comment on the issue or idea before you start, so your work is not wasted.
- **One change per PR.** Unrelated fixes go in separate PRs; they are reviewed and merged faster.
- **Link the issue** with `Fixes #123` in the description.
- **Test on a running container** built from your branch, and say how you tested.
- **Screenshots** for any UI change, before and after.
- **No translation changes** in code PRs. Translations go through Weblate.
- **AI-assisted code is fine** as long as you have read, understood and tested every line. Tick the box in the PR template.
- **The web UI is being rebuilt.** Large changes to the current templates and CSS are unlikely to be merged; small fixes are welcome.
- Keep the PR up to date with `main`. PRs waiting on the author for a long time are marked stale and closed; you can always reopen.

## Translations

Translations are managed on **[Hosted Weblate](https://hosted.weblate.org/projects/calibre-web-automated/)**. Sign in, pick your language and translate in the browser; Weblate checks placeholders for you and sends the work to this repository as a pull request.

[![Translation status](https://hosted.weblate.org/widget/calibre-web-automated/svg-badge.svg)](https://hosted.weblate.org/projects/calibre-web-automated/)

Please don't open pull requests that edit `messages.po` files directly; they conflict with Weblate and are closed automatically with a link back here. Missing your language? Use "Start new translation" on Weblate.

## What to expect

- New issues are triaged within **7 days**: labelled, answered, or asked for more information.
- Pull requests get a first response within **14 days**.
- Issues and PRs with no activity are marked `stale` and closed two weeks later unless someone replies. The stale message asks a question (usually "does this still happen on the latest release?"); answering it keeps the item open.
- Fixes are labelled `status: fixed-in-dev` when merged and closed when they ship in a release.

## Community rules

Issues, PRs and Discussions are for Calibre-Web-Automated. Please don't advertise other projects, forks or services in them. Comments that do will be hidden or removed.

## Labels

Labels are grouped by prefix: type (`bug`, `feature`, ...), `area:`, `status:` and `priority:`. The full list with descriptions is in [`.github/labels.yml`](.github/labels.yml).
