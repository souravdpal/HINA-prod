FROM archlinux:latest

RUN pacman -Syu --noconfirm --needed \
    base-devel git sudo curl wget gnupg jq ripgrep zstd unzip \
    python python-pip nodejs npm shellcheck strace coreutils \
 && pacman-key --init && pacman-key --populate archlinux \
 && pacman -Scc --noconfirm

RUN mkdir -p /workspace /tmp/work

WORKDIR /workspace
CMD ["sleep", "infinity"]