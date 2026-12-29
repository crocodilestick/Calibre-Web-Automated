# syntax=docker/dockerfile:1

# Simple Example Build Command:
# docker build \
# --tag crocodilestick/calibre-web-automated:dev \
# --build-arg="BUILD_DATE=27-09-2024 12:06" \
# --build-arg="VERSION=2.1.0-test-5" .

# Good guide on how to set up a buildx builder here:
# https://a-berahman.medium.com/simplifying-docker-multiplatform-builds-with-buildx-3d7efd670f58

# Multi-Platform Example Build & Push Command:
# docker buildx build \
# --push \
# --platform linux/amd64,linux/arm64, \
# --build-arg="BUILD_DATE=02-08-2024 20:52" \
# --build-arg="VERSION=2.1.0" \
# --tag crocodilestick/calibre-web-automated:latest .

# ==========================================================================
# STAGE 1: Dependencies - Install system packages and Python dependencies
# ==========================================================================
ARG CALIBRE_RELEASE=9.21.0
ARG KEPUBIFY_RELEASE=v4.0.4
# kepubify is built from source: its last release binaries (2022) carry an old Go
# standard library that scanners flag with critical CVEs (#1449).
ARG GO_IMAGE=golang:1.27-trixie
ARG S6_OVERLAY_VERSION=3.2.1.0
# Both stages must use the same Python build: the venv in /lsiopy links to its interpreter.
ARG PYTHON_IMAGE=python:3.13-slim-trixie

FROM ${GO_IMAGE} AS kepubify

ARG KEPUBIFY_RELEASE

# Release source with a current Go toolchain and current golang.org/x modules.
RUN \
  echo "**** build kepubify ${KEPUBIFY_RELEASE} ****" && \
  git clone --depth 1 --branch "${KEPUBIFY_RELEASE}" https://github.com/pgaskin/kepubify /src && \
  cd /src && \
  GOFLAGS=-mod=mod go get golang.org/x/text@latest golang.org/x/sync@latest && \
  CGO_ENABLED=0 GOFLAGS=-mod=mod go build -trimpath \
    -ldflags "-s -w -X main.version=${KEPUBIFY_RELEASE}" \
    -o /usr/bin/kepubify ./cmd/kepubify && \
  /usr/bin/kepubify --version

FROM ${PYTHON_IMAGE} AS dependencies

ARG CALIBRE_RELEASE
ARG KEPUBIFY_RELEASE

# Set the default shell for the following RUN instructions to bash instead of sh
SHELL ["/bin/bash", "-c"]

# STEP 1 - Install build packages
RUN \
  apt-get update && \
  apt-get install -y --no-install-recommends \
  build-essential \
  libldap2-dev \
  libsasl2-dev \
  ca-certificates \
  curl \
  xz-utils \
  binutils && \
  # Install lsof 4.99.5 from source to fix hanging issue with 4.95 (issue #654)
  echo "**** install lsof 4.99.5 from source ****" && \
  LSOF_VERSION="4.99.5" && \
  curl -L "https://github.com/lsof-org/lsof/archive/${LSOF_VERSION}.tar.gz" -o /tmp/lsof.tar.gz && \
  cd /tmp && \
  tar -xzf lsof.tar.gz && \
  cd "lsof-${LSOF_VERSION}" && \
  ./Configure -n linux && \
  make && \
  cp lsof /usr/bin/lsof && \
  chmod 755 /usr/bin/lsof && \
  cd / && \
  rm -rf /tmp/lsof*

# STEP 2 - Set up Python virtual environment
# (the /lsiopy path is kept from the linuxserver base so scripts and user setups keep working)
RUN \
  python3 -m venv /lsiopy && \
  /lsiopy/bin/pip install -U --no-cache-dir \
  pip \
  wheel

# STEP 3 - Copy requirements files and install Python packages
# Copy only requirements files first to leverage Docker layer caching
COPY --chown=abc:abc requirements.txt optional-requirements.txt /app/calibre-web-automated/

RUN \
  # STEP 3.1 - Install the packages listed in 'requirements.txt' and 'optional-requirements.txt'
  # from PyPI (manylinux wheels for amd64 and arm64; python-ldap builds against libldap2-dev)
  /lsiopy/bin/pip install -U --no-cache-dir -r \
  /app/calibre-web-automated/requirements.txt -r /app/calibre-web-automated/optional-requirements.txt && \
  # STEP 3.2 - google-api-python-client ships discovery files for ~600 Google APIs (~100 MB).
  # Keep those CWA uses: Google Drive, and Gmail with the sign-in for it (cps/services/gmail.py).
  find /lsiopy/lib/python3.13/site-packages/googleapiclient/discovery_cache/documents \
  -type f -name '*.json' ! -name 'drive.v*.json' \
  ! -name 'gmail.v1.json' ! -name 'oauth2.v2.json' -delete && \
  SP=/lsiopy/lib/python3.13/site-packages && \
  # STEP 3.3 - pycountry's translated country/language names (~17 MB): CWA translates language
  # names itself (cps/iso_language_names.py), comicapi only uses the codes.
  rm -rf $SP/pycountry/locales && \
  /lsiopy/bin/python -c 'import pycountry; pycountry.languages.get(alpha_3="deu")' && \
  # STEP 3.4 - pip is only needed to build the venv
  /lsiopy/bin/python -m pip uninstall -y pip

# STEP 5 - Install Calibre
RUN \
  # STEP 5.1 - Make the /app/calibre directory for the installed files
  mkdir -p /app/calibre && \
  # STEP 5.2 - Download the desired version of Calibre, determined by the CALIBRE_RELEASE variable and the architecture of the build environment
  if [ "$(uname -m)" == "x86_64" ]; then \
  curl -o \
  /calibre.txz -L \
  "https://download.calibre-ebook.com/${CALIBRE_RELEASE}/calibre-${CALIBRE_RELEASE}-x86_64.txz"; \
  elif [ "$(uname -m)" == "aarch64" ]; then \
  curl -o \
  /calibre.txz -L \
  "https://download.calibre-ebook.com/${CALIBRE_RELEASE}/calibre-${CALIBRE_RELEASE}-arm64.txz"; \
  fi && \
  # STEP 5.3 - Extract the downloaded file to /app/calibre
  tar xf \
  /calibre.txz -C \
  /app/calibre && \
  # STEP 5.3.1 - Remove the ABI tag from the extracted libQt6* files to allow them to be used on older kernels
  # Removed in V3.1.4 because it was breaking Calibre features that require Qt6. Replaced with a kernel check in the cwa-init service
  # STEP 5.4 - Delete the extracted calibre.txz to save space in final image
  rm /calibre.txz

# STEP 5.5 - Remove the parts of calibre CWA never runs (GUI programs, text-to-speech, audio/video,
# device drivers, recipes). PDF output (Qt WebEngine) and all book formats are kept.
COPY scripts/slim-calibre.sh /tmp/slim-calibre.sh
RUN \
  bash /tmp/slim-calibre.sh /app/calibre && \
  rm /tmp/slim-calibre.sh && \
  # STEP 5.6 - calibre's Qt links libEGL, libGLX (glvnd stubs) and, from calibre 9.21, libgbm, but never
  # loads a GPU driver (it renders headless). On Debian the packages that ship them pull in mesa and LLVM
  # (~180 MB), so copy just these libraries into the final image instead of installing the packages.
  # libgbm itself only needs libdrm and libexpat; mesa's gallium backend is a plugin it loads on demand.
  apt-get update && apt-get install -y --no-install-recommends libgbm1 libegl1 libglx0 && \
  mkdir -p /glvnd-stubs && \
  cp -a /usr/lib/$(uname -m)-linux-gnu/libEGL.so.1* /usr/lib/$(uname -m)-linux-gnu/libGLX.so.0* \
  /usr/lib/$(uname -m)-linux-gnu/libgbm.so.1* /glvnd-stubs/

# ============================================================================
# STAGE 1b: Frontend - Build the SvelteKit app
# ============================================================================
FROM node:22-alpine AS frontend

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci --no-audit --no-fund
# The app carries the wiki (search, ? marks and /wiki), compiled from the website's Markdown.
COPY website/src/sidebar.mjs /website/src/
COPY website/src/content/ /website/src/content/
COPY website/src/assets/ /website/src/assets/
# Its translations, and the app's own for the names of the settings pages.
COPY website/i18n/ /website/i18n/
COPY cps/translations/ /cps/translations/
COPY frontend/ ./
RUN npm run build

# ============================================================================
# STAGE 2: Final - Build the final runtime image
# ============================================================================
FROM ${PYTHON_IMAGE}

ARG BUILD_DATE
ARG VERSION
ARG CALIBRE_RELEASE
ARG KEPUBIFY_RELEASE
ARG S6_OVERLAY_VERSION

LABEL build_version="Version:- ${VERSION}"
LABEL build_date="${BUILD_DATE}"
LABEL maintainer="CrocodileStick"

# Set the default shell for the following RUN instructions to bash instead of sh
SHELL ["/bin/bash", "-c"]

ENV PATH="/lsiopy/bin:/command:$PATH" \
  VIRTUAL_ENV=/lsiopy \
  HOME=/config \
  TERM=xterm \
  S6_CMD_WAIT_FOR_SERVICES_MAXTIME=0 \
  S6_VERBOSITY=1

# Install only runtime packages (no build tools)
RUN \
  # unrar lives in Debian's non-free component
  sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources && \
  apt-get update && \
  # pick up Debian security fixes newer than the base image (e.g. libbrotli1)
  apt-get upgrade -y --no-install-recommends && \
  echo "**** install runtime packages ****" && \
  apt-get install -y --no-install-recommends \
  ca-certificates \
  tini \
  curl \
  netcat-openbsd \
  procps \
  tzdata \
  xz-utils \
  imagemagick \
  # drawn covers (cps/drawn_cover.py): Hebrew and Arabic; Chinese, Japanese and Korean. 7 MB
  fonts-dejavu-core \
  fonts-wqy-microhei \
  # Pillow loads this for right-to-left titles; without it Hebrew and Arabic get no drawn cover
  libfribidi0 \
  ghostscript \
  libldap2 \
  libmagic1t64 \
  libsasl2-2 \
  libxi6 \
  libxslt1.1 \
  xdg-utils \
  inotify-tools \
  unrar \
  nano \
  sqlite3 \
  zip \
  gettext \
  libasound2t64 \
  libxtst6 \
  libxrandr2 \
  libxkbfile1 \
  libxcomposite1 \
  libxcursor1 \
  libxfixes3 \
  libxrender1 \
  libopengl0 \
  libglvnd0 \
  libdrm2 \
  libxcb-dri3-0 \
  libnss3 \
  libxkbcommon0 \
  libxdamage1 && \
  # s6-overlay: process supervisor and init (PID 1), as in the linuxserver base
  case "$(uname -m)" in x86_64) S6_ARCH=x86_64 ;; aarch64) S6_ARCH=aarch64 ;; *) echo "unsupported arch"; exit 1 ;; esac && \
  for t in noarch ${S6_ARCH} symlinks-noarch; do \
  curl -fsSL -o /tmp/s6-$t.tar.xz "https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-$t.tar.xz" && \
  curl -fsSL -o /tmp/s6-$t.tar.xz.sha256 "https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-$t.tar.xz.sha256" && \
  echo "$(cut -d' ' -f1 /tmp/s6-$t.tar.xz.sha256)  /tmp/s6-$t.tar.xz" | sha256sum -c - && \
  tar -C / -Jxpf /tmp/s6-$t.tar.xz; \
  done && \
  # replaced by root/usr/bin/with-contenv (applies UMASK), copied in STEP 7
  rm -f /usr/bin/with-contenv && \
  # app user; cwa-user-setup moves it to PUID/PGID at start
  groupadd -g 911 abc && \
  useradd -u 911 -g 911 -d /config -s /bin/false abc && \
  mkdir -p /app /config /defaults && \
  # Cleanup
  rm -rf \
  /tmp/* \
  /var/lib/apt/lists/* \
  /var/tmp/* \
  /root/.cache

# Copy installed dependencies from the dependencies stage
COPY --from=dependencies /lsiopy /lsiopy
COPY --from=kepubify /usr/bin/kepubify /usr/bin/kepubify
COPY --from=dependencies /app/calibre /app/calibre
COPY --from=dependencies /usr/bin/lsof /usr/bin/lsof
COPY --from=dependencies /glvnd-stubs/ /usr/local/lib/
# Register the libEGL/libGLX/libgbm copies in /usr/local/lib
RUN ldconfig

# STEP 6 - Copy application files
# Copy the rest of the application code (changes most frequently)
COPY --chown=abc:abc . /app/calibre-web-automated/
COPY --from=frontend --chown=abc:abc /frontend/build /app/calibre-web-automated/frontend/build

# STEP 7 - Configure application
RUN \
  # STEP 7.1 - Move contents of /app/calibre-web-automated/root to / and delete the /app/calibre-web-automated/root directory
  cp -R /app/calibre-web-automated/root/* / && \
  rm -R /app/calibre-web-automated/root/ && \
  # STEP 7.2 - Run CWA install script to make required dirs, set script permissions and add aliases for CLI commands  ect.
  chmod +x /app/calibre-web-automated/scripts/setup-cwa.sh && \
  /app/calibre-web-automated/scripts/setup-cwa.sh && \
  # STEP 7.3 - Create koplugin.zip from KOReader plugin folder
  echo "~~~~ Creating koplugin.zip from KOReader plugin folder... ~~~~" && \
  if [ -d "/app/calibre-web-automated/koreader/plugins/cwasync.koplugin" ]; then \
  cd /app/calibre-web-automated/koreader/plugins && \
  # Calculate digest of all files in the plugin for debugging purposes
  echo "Calculating digest of plugin files..." && \
  PLUGIN_DIGEST=$(find cwasync.koplugin -type f -name "*.lua" -o -name "*.json" | sort | xargs sha256sum | sha256sum | cut -d' ' -f1) && \
  echo "Plugin digest: $PLUGIN_DIGEST" && \
  # Create a file named after the digest inside the plugin folder
  echo "Plugin files digest: $PLUGIN_DIGEST" > cwasync.koplugin/${PLUGIN_DIGEST}.digest && \
  echo "Build date: $(date)" >> cwasync.koplugin/${PLUGIN_DIGEST}.digest && \
  echo "Files included:" >> cwasync.koplugin/${PLUGIN_DIGEST}.digest && \
  find cwasync.koplugin -type f -name "*.lua" -o -name "*.json" | sort >> cwasync.koplugin/${PLUGIN_DIGEST}.digest && \
  zip -r koplugin.zip cwasync.koplugin/ && \
  echo "Created koplugin.zip from cwasync.koplugin folder with digest file: ${PLUGIN_DIGEST}.digest"; \
  else \
  echo "Warning: cwasync.koplugin folder not found, skipping zip creation"; \
  fi && \
  # STEP 7.4 - Move koplugin.zip to static directory
  if [ -f "/app/calibre-web-automated/koreader/plugins/koplugin.zip" ]; then \
  mkdir -p /app/calibre-web-automated/cps/static && \
  cp /app/calibre-web-automated/koreader/plugins/koplugin.zip /app/calibre-web-automated/cps/static/ && \
  echo "Moved koplugin.zip to static directory"; \
  else \
  echo "Warning: koplugin.zip not found, skipping move to static directory"; \
  fi && \
  # STEP 7.5 - ADD files referencing the versions of the installed main packages
  echo "$VERSION" >| /app/CWA_RELEASE && \
  echo "$KEPUBIFY_RELEASE" >| /app/KEPUBIFY_RELEASE && \
  echo "$CALIBRE_RELEASE" > /CALIBRE_RELEASE && \
  # STEP 7.6 - gettext was only needed to compile the translations above
  apt-get -y purge gettext && apt-get -y autoremove && rm -rf /var/lib/apt/lists/*

# Use the container's CA store for outgoing HTTPS (Hardcover, OAuth, metadata providers)
# instead of Python's bundled certifi list, so CAs added below or mounted over the store
# are trusted (#999). The store already holds the usual public roots.
ENV REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
  SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

# glibc keeps a separate pool of freed memory for every few threads, and the web workers run
# many threads. Two pools: 1.26 GB instead of 1.63 GB after 30 minutes of heavy load.
ENV MALLOC_ARENA_MAX=2

# Ports and volumes
WORKDIR /config
# The default port CWA listens on. Can be overridden with the CWA_PORT_OVERRIDE environment variable.
EXPOSE 8083
VOLUME /config
VOLUME /cwa-book-ingest
VOLUME /calibre-library

# Health check for container orchestration
# Uses shell form to support environment variable substitution for CWA_PORT_OVERRIDE
# It probes /health/live, which touches no database: probing / ran the calibre session
# check every 30 s and kept an idle server reading metadata.db (#1192).
# No -L: curl -f fails only on 400 and above, so a redirect still passes.
# curl gets its own time limits so a hung web server fails the check cleanly instead of
# Docker killing curl at --timeout and leaving the connection open (from #1335).
HEALTHCHECK --interval=30s --timeout=3s --start-period=120s --retries=3 \
  CMD curl -fs --connect-timeout 1 --max-time 2 http://localhost:${CWA_PORT_OVERRIDE:-8083}/health/live || curl -fs -k --connect-timeout 1 --max-time 2 https://localhost:${CWA_PORT_OVERRIDE:-8083}/health/live || exit 1

ENTRYPOINT ["/usr/local/bin/cwa-entrypoint"]
