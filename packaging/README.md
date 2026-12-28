# Running CWA without Docker

Docker is the supported install. This is for people who want CWA on a plain
Linux box (a VM, an LXC container, a NAS with Python). It is community
supported: bug reports are welcome, but check that the same thing happens in
Docker before you open one.

Same code as the image: one `cwa run` process starts the web app (gunicorn) and
the job worker (ingest, conversions, e-mail, nightly jobs) and restarts either if
it dies.

## What you need

- Linux, Python 3.10 or newer with `venv` (3.13 is what the image uses)
- `libmagic`, and ImageMagick for covers
- on Python 3.13 or newer (Debian 13, Ubuntu 26.04), a C++ compiler and the Python
  headers: two of the packages CWA uses have no ready-made build there, so pip compiles them

  On Debian or Ubuntu, this installs all of the above:
  `sudo apt install python3-venv build-essential python3-dev libmagic1 libmagickwand-dev`
- **calibre** for anything other than adding EPUBs: other formats, conversions,
  sending to Kindle as another format. EPUB ingest works without it. See
  [Calibre](#calibre) below: `cwa install-calibre` or one button in Settings.
- Nothing extra for Kobo sync: `cwa install-calibre` adds `kepubify`, and calibre alone can make KEPUBs too

## Install

1. Build the wheel (or download one from a release):
   ```sh
   packaging/build-wheel.sh          # needs node/npm for the web app
   ```
2. Make a user and a virtualenv, and install:
   ```sh
   sudo useradd --system --home /var/lib/cwa --create-home cwa
   sudo python3 -m venv /opt/cwa/venv
   sudo /opt/cwa/venv/bin/pip install dist/calibre_web_automated-*.whl
   # LDAP login: write out the file name, 'dist/calibre_web_automated-5.0.0-py3-none-any.whl[ldap]'
   # (needs build-essential python3-dev libldap2-dev libsasl2-dev)
   ```
3. Settings (without a checkout, download this file and the one in step 4 from
   `https://raw.githubusercontent.com/crocodilestick/Calibre-Web-Automated/main/packaging/`):
   ```sh
   sudo mkdir -p /etc/cwa
   sudo cp packaging/cwa.env.example /etc/cwa/cwa.env   # edit the folders if you like
   ```
4. Start it:
   ```sh
   sudo cp packaging/systemd/cwa.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now cwa
   ```
5. Add a `cwa` command that runs as the service's user with the service's settings. The commands below need it:
   ```sh
   sudo tee /usr/local/bin/cwa >/dev/null <<'EOF'
   #!/bin/sh
   exec sudo -u cwa sh -c 'set -a; . /etc/cwa/cwa.env; exec /opt/cwa/venv/bin/cwa "$@"' cwa "$@"
   EOF
   sudo chmod +x /usr/local/bin/cwa
   ```
6. Open `http://<host>:8083`, log in as `admin` / `admin123` and change the password.

Without systemd: `/opt/cwa/venv/bin/cwa run` in a terminal, as the user that should own the files.
With no settings everything goes under `~/.local/share/calibre-web-automated/`.

## Calibre

`cwa install-calibre` (or **Settings → Server → Calibre → Install calibre**) downloads
the same calibre version the Docker image uses (9.21.0), removes the parts CWA never
runs with the image's `slim-calibre.sh` (PDF output kept), and puts it in
`<config>/.cwa/calibre` (about 535 MB), which `cwa` keeps on PATH. It also puts
kepubify (the image's version, checked against a pinned SHA-256) beside it: Kobo KEPUBs
come out 30 to 40 times faster and keep the book's chapter files, which Kobo reading
position sync relies on. A failed kepubify download is not fatal; calibre then makes
the KEPUBs. A running CWA finds both by itself; no restart or setting is needed.

It checks the machine first and stops with the reason when calibre can't run there:

- x86_64 or arm64 only (32-bit Raspberry Pi OS has no calibre build)
- glibc 2.38 or newer: Debian 13, Ubuntu 24.04 or newer; Alpine (musl) can't run it
- calibre's runtime libraries, e.g.
  `sudo apt install libegl1 libopengl0 libglx0 libgbm1 libnss3 libxkbcommon0 libasound2t64 libxtst6 libxrandr2 libxdamage1 libxcomposite1 libxcursor1 libxi6 libxkbfile1 libfontconfig1`
  (the check lists only the missing ones)
- a kernel older than 6.0 also needs `binutils`

There is no fallback to an older calibre: on a machine that fails the check, use
Docker, or install your distribution's calibre package (`apt install calibre`, older
and untested with CWA). `cwa install-calibre --check` only runs the check.

## Commands

| Command | Does |
| --- | --- |
| `cwa run` | init, then web app + worker, restarted if they die (what systemd runs) |
| `cwa init` | create folders, `app.db` and an empty library if there is none; safe to repeat |
| `cwa web` / `cwa worker` | just one of the two, for debugging |
| `cwa password admin:NEWPASS` | set a password |
| `cwa install-calibre [--check]` | download calibre for other formats and conversions |
| `cwa paths` | print where config, library and ingest folder are |

`cwa` refuses to run as root (set `CWA_ALLOW_ROOT=1` if you really mean it).

## An existing library

Point `CWA_LIBRARY_DIR` at it in `/etc/cwa/cwa.env` (the folder holding
`metadata.db`, or a folder above it), add that folder to `ReadWritePaths=` in the
unit, and make sure the `cwa` user can write it. CWA never moves or chowns your
library.

## Differences from Docker

- No ownership fixing (`PUID`/`PGID`): files belong to the user CWA runs as.
- The version files live in the config folder, not beside the code. Folders come from the `CWA_*` variables in the env file.
- Updating: install the new wheel into the venv and `systemctl restart cwa`.
- New EPUBs are added with the native writer by default (`CWA_LIBRARY_WRITER=native`),
  which needs no calibre. It skips calibre's cover extraction and metadata.opf;
  `CWA_LIBRARY_WRITER=cache` (needs calibre) adds books the way calibre does.

## Releases

`.github/workflows/release-packages.yml` runs when a full release is published in the public
repo. It builds the wheel and a tarball with the web app already built, installs each in a clean
virtualenv, adds a book, attaches both to the release and publishes the wheel to PyPI. It stops
if the release tag doesn't match `VERSION` in `calibre_web_automated/_version.py`.

PyPI needs one set-up, before the first release: on https://pypi.org/manage/account/publishing/
add a pending GitHub publisher with project `calibre-web-automated`, owner `crocodilestick`,
repository `Calibre-Web-Automated`, workflow `release-packages.yml`, environment `pypi`. Without it
only the PyPI job fails; add the publisher, then use "Re-run failed jobs" on that run.

To try the packages locally:

```sh
packaging/build-wheel.sh && packaging/build-tarball.sh
packaging/test-package.sh dist/calibre_web_automated-*.whl
```
