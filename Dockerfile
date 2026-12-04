# ithaca: a terminal workspace for coding agents.
# Claude Code full screen, tabs across the top (Claude, Local AI, Sidecar, Agents, Shell), a shortcut bar along
# the bottom, a project picker and a command palette. Reached over SSH with keys only.
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b

ARG USERNAME=dev
ARG UID=1000
ARG GID=1000
ENV DEBIAN_FRONTEND=noninteractive LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 TZ=Etc/UTC \
    ITHACA_USER=${USERNAME} PATH=/opt/ithaca/bin:$PATH

# Ubuntu's image drops /usr/share/doc; fzf's zsh key bindings live there, so keep that one folder.
RUN echo 'path-include=/usr/share/doc/fzf/*' >> /etc/dpkg/dpkg.cfg.d/excludes \
    && apt-get update && apt-get install -y --no-install-recommends \
      zsh zsh-autosuggestions zsh-syntax-highlighting tmux git openssh-server openssh-client \
      ca-certificates curl xz-utils unzip less nano vim-tiny jq \
      python3 python3-venv python3-pip build-essential \
      fzf bat eza zoxide btop ripgrep fd-find \
      locales tzdata sudo procps iproute2 iputils-ping lsof \
    && locale-gen en_US.UTF-8 \
    && ln -sf /usr/bin/batcat /usr/local/bin/bat && ln -sf /usr/bin/fdfind /usr/local/bin/fd \
    && rm -rf /var/lib/apt/lists/*

# Tools Ubuntu doesn't package, pinned to a release and checked against its published SHA-256.
ARG NODE_VERSION=22.23.5
ARG NODE_SHA256=cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8
ARG STARSHIP_VERSION=1.27.0
ARG STARSHIP_SHA256=10c8eb4cb3b761d9bf59ea828444c2dab36c900b7d69a69e08814b286969df89
ARG LAZYGIT_VERSION=0.66.3
ARG LAZYGIT_SHA256=0a23f429a95f0d09db298b3c291536d818de066aa5a85c255806f0490ff6656b
ARG SIDECAR_VERSION=1.17.1
ARG SIDECAR_SHA256=f0122d00e1e991eaeb4a7547893da805932d85393213b4be180ef717a23ea0e8
ARG ABTOP_VERSION=0.5.5
ARG ABTOP_SHA256=ae2f264561c11751748b4a6fb254a1648d5951fb541cf6d8e074f2cf75bdedf8
ARG OPENCODE_VERSION=2.3.0
ARG OPENCODE_SHA256=fc0f81522aceeabac47693d88389efa2bc517ce74c2c38fd6967819fcc6e4d3b
# GitHub CLI: Claude Code's status line uses it for the branch's pull request.
ARG GH_VERSION=2.104.0
ARG GH_SHA256=98cb101ad87dbbd3f6b2f2bfcbd43197ccd07643140121d8a9cfaa91eadbc24e
RUN set -eux; cd /tmp; \
    fetch() { curl -fsSLo "$1" "$2"; echo "$3  $1" | sha256sum -c -; }; \
    fetch node.tar.xz "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" "$NODE_SHA256"; \
    tar -xJf node.tar.xz -C /usr/local --strip-components=1 --exclude='*.md' --exclude=LICENSE; \
    fetch starship.tgz "https://github.com/starship/starship/releases/download/v${STARSHIP_VERSION}/starship-x86_64-unknown-linux-musl.tar.gz" "$STARSHIP_SHA256"; \
    tar -xzf starship.tgz -C /usr/local/bin starship; \
    fetch lazygit.tgz "https://github.com/jesseduffield/lazygit/releases/download/v${LAZYGIT_VERSION}/lazygit_${LAZYGIT_VERSION}_linux_x86_64.tar.gz" "$LAZYGIT_SHA256"; \
    tar -xzf lazygit.tgz -C /usr/local/bin lazygit; \
    fetch sidecar.tgz "https://github.com/marcus/sidecar/releases/download/v${SIDECAR_VERSION}/sidecar_${SIDECAR_VERSION}_linux_amd64.tar.gz" "$SIDECAR_SHA256"; \
    tar -xzf sidecar.tgz -C /usr/local/bin sidecar; \
    fetch abtop.txz "https://github.com/graykode/abtop/releases/download/v${ABTOP_VERSION}/abtop-x86_64-unknown-linux-gnu.tar.xz" "$ABTOP_SHA256"; \
    tar -xJf abtop.txz -C /usr/local/bin --strip-components=1 abtop-x86_64-unknown-linux-gnu/abtop; \
    fetch opencode.tgz "https://github.com/anomalyco/opencode/releases/download/v${OPENCODE_VERSION}/opencode-linux-x64.tar.gz" "$OPENCODE_SHA256"; \
    tar -xzf opencode.tgz -C /usr/local/bin opencode; \
    fetch gh.tgz "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_amd64.tar.gz" "$GH_SHA256"; \
    tar -xzf gh.tgz -C /usr/local/bin --strip-components=2 "gh_${GH_VERSION}_linux_amd64/bin/gh"; \
    rm -f /tmp/*.t*; \
    node --version; starship --version | head -1; lazygit --version | head -c 60; echo; \
    for b in sidecar abtop opencode gh; do test -x "/usr/local/bin/$b"; done

# The person using the workspace. Sudo works inside the container only.
RUN userdel -r ubuntu 2>/dev/null || true; \
    groupadd -g "$GID" "$USERNAME" && useradd -u "$UID" -g "$GID" -m -s /usr/bin/zsh "$USERNAME"; \
    echo "$USERNAME ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/ithaca && chmod 440 /etc/sudoers.d/ithaca; \
    mkdir -p /run/sshd

COPY bin/ /opt/ithaca/bin/
COPY config/ /opt/ithaca/config/
COPY themes/ /opt/ithaca/themes/
COPY rootfs/ /
# COPY carries the build machine's folder permissions, and git doesn't record them: reset the system folders
# rootfs/ touches, or SSH refuses keys under a group-writable /etc.
RUN chmod 755 / /etc /etc/ssh /etc/ssh/sshd_config.d /usr /usr/local /usr/local/bin \
    && chmod 644 /etc/ssh/sshd_config.d/00-ithaca.conf \
    && chmod 755 /opt/ithaca/bin/* /usr/local/bin/ithaca-entrypoint && chmod -R a+rX /opt/ithaca \
    && sed -i "s/__USER__/${USERNAME}/" /etc/ssh/sshd_config.d/00-ithaca.conf

EXPOSE 2222
HEALTHCHECK --interval=60s --timeout=5s CMD bash -c '</dev/tcp/127.0.0.1/2222' || exit 1
ENTRYPOINT ["/usr/local/bin/ithaca-entrypoint"]
