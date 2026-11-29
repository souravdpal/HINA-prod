FROM debian:trixie-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH=/opt/venv/bin:$PATH

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl wget gnupg sudo git openssh-client \
    build-essential cmake pkg-config libssl-dev libffi-dev \
    python3 python3-venv python3-dev python3-pip \
    nodejs npm \
    jq ripgrep fd-find tree file less vim nano \
    unzip zip xz-utils zstd bzip2 \
    shellcheck strace procps iproute2 iputils-ping dnsutils \
    sqlite3 libsqlite3-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python3 -m venv /opt/venv && pip install --no-cache-dir \
    requests httpx aiohttp beautifulsoup4 lxml pyyaml python-dotenv \
    numpy pandas scipy matplotlib \
    pillow openpyxl pypdf python-docx \
    pydantic rich pytest ruff mypy

RUN mkdir -p /workspace /tmp/work

WORKDIR /workspace
CMD ["sleep", "infinity"]