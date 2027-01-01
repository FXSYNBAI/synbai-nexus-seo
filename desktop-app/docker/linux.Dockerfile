# syntax=docker/dockerfile:1.7
FROM python:3.12-slim-bookworm AS builder

ARG APP_VERSION=0.2.2.3
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/src/src

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential ccache patchelf dpkg-dev ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt "Nuitka[onefile]==4.4.4"
COPY . .

RUN --mount=type=cache,target=/root/.cache/ccache set -eux; \
    APP_FILE="Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-x86_64"; \
    python -m nuitka --assume-yes-for-downloads --onefile \
      --include-module=app \
      --include-package=fastapi \
      --include-package=uvicorn \
      --include-data-dir=src/synbai_nexus/static=synbai_nexus/static \
      --output-dir=/build --output-filename="$APP_FILE" run_local.py; \
    mkdir -p /out /tmp/portable/Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-x86_64 \
      /tmp/deb/DEBIAN /tmp/deb/usr/lib/synbai-nexus-free-forever \
      /tmp/deb/usr/bin /tmp/deb/usr/share/applications \
      /tmp/deb/usr/share/doc/synbai-nexus-free-forever; \
    install -m 0755 "/build/$APP_FILE" "/tmp/portable/Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-x86_64/$APP_FILE"; \
    install -m 0755 "/build/$APP_FILE" /tmp/deb/usr/lib/synbai-nexus-free-forever/app; \
    printf '%s\n' '#!/bin/sh' 'exec /usr/lib/synbai-nexus-free-forever/app "$@"' > /tmp/deb/usr/bin/synbai-nexus-free-forever; \
    chmod 0755 /tmp/deb/usr/bin/synbai-nexus-free-forever; \
    printf '%s\n' \
      'Package: synbai-nexus-free-forever' \
      "Version: ${APP_VERSION}" \
      'Section: science' \
      'Priority: optional' \
      'Architecture: amd64' \
      'Depends: libc6 (>= 2.36), libstdc++6' \
      'Maintainer: PLOESTEANU DAN VICTOR PFA' \
      'Description: Free Forever quantitative strategy research workspace' \
      > /tmp/deb/DEBIAN/control; \
    printf '%s\n' \
      '[Desktop Entry]' \
      'Type=Application' \
      'Name=Synbai Nexus Free Forever' \
      'Comment=Quantitative strategy research workspace' \
      'Exec=/usr/bin/synbai-nexus-free-forever' \
      'Terminal=true' \
      'Categories=Development;Finance;' \
      > /tmp/deb/usr/share/applications/synbai-nexus-free-forever.desktop; \
    cp /src/LICENSE /tmp/deb/usr/share/doc/synbai-nexus-free-forever/LICENSE; \
    cp /src/src/synbai_nexus/static/third-party-notices.txt /tmp/deb/usr/share/doc/synbai-nexus-free-forever/third-party-notices.txt; \
    dpkg-deb --build --root-owner-group /tmp/deb "/out/Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-amd64.deb"; \
    cp /src/LICENSE "/tmp/portable/Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-x86_64/LICENSE"; \
    cp /src/src/synbai_nexus/static/third-party-notices.txt "/tmp/portable/Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-x86_64/third-party-notices.txt"; \
    printf '%s\n' \
      'Run the executable, then open http://127.0.0.1:8765 in a browser.' \
      'The first launch creates local application data under ~/.local/share/synbai-nexus-free-forever.' \
      > "/tmp/portable/Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-x86_64/README.txt"; \
    tar -C /tmp/portable -czf "/out/Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-x86_64.tar.gz" \
      "Synbai-Nexus-Free-Forever-${APP_VERSION}-linux-x86_64"; \
    sha256sum /out/*.deb /out/*.tar.gz > /out/SHA256SUMS

FROM scratch AS output
COPY --from=builder /out/ /out/
