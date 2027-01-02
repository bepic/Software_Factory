# Holds the factory, the tools its agents run in, and nothing of the owner's.
# The runner is root here, so that it can start agents as a user with fewer rights.
FROM node:22-bookworm-slim AS node

FROM ubuntu:24.04

ARG UV_VERSION=0.11.32
ARG CLAUDE_VERSION=2.1.358
ARG OPENCODE_VERSION=1.19.6
ARG GH_VERSION=2.108.0
ARG GH_SHA256_AMD64=09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e
ARG GH_SHA256_ARM64=46bb1b078dc84ce817b6a14dc1eeb3e1d7c7e6c16f61a84b73ed8a2f4466df02

RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        ca-certificates curl git nftables python3 python3-pip ripgrep tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && npm install --global \
        "@anthropic-ai/claude-code@$CLAUDE_VERSION" "opencode-ai@$OPENCODE_VERSION" \
    && pip install --no-cache-dir --break-system-packages "uv==$UV_VERSION"
RUN arch="$(dpkg --print-architecture)" \
    && case "$arch" in amd64) sum=$GH_SHA256_AMD64 ;; arm64) sum=$GH_SHA256_ARM64 ;; esac \
    && curl -fsSL -o /tmp/gh.tar.gz "https://github.com/cli/cli/releases/download/v$GH_VERSION/gh_${GH_VERSION}_linux_$arch.tar.gz" \
    && echo "$sum  /tmp/gh.tar.gz" | sha256sum --check \
    && tar -xzf /tmp/gh.tar.gz -C /tmp \
    && mv "/tmp/gh_${GH_VERSION}_linux_$arch/bin/gh" /usr/local/bin/gh \
    && rm -r /tmp/gh*

# git asks gh for a login, and gh only has one where GH_TOKEN is set.
RUN git config --system credential.https://github.com.helper "!gh auth git-credential"

# Agents run as this user. The volumes start out with the rights given here.
# The status page has a user of its own, because it shows the work of every project.
RUN useradd --create-home agent \
    && useradd --system page \
    && mkdir -p /home/agent/.cache /work /page \
    && chown root:page /page \
    && chmod 750 /page \
    && git config --file /home/agent/.gitconfig safe.directory "*" \
    && chown -R agent:agent /home/agent

ENV LANG=C.UTF-8 DISABLE_AUTOUPDATER=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /opt/factory
COPY pyproject.toml uv.lock ./
COPY src src
RUN uv sync --locked --no-dev --no-editable
COPY factory.toml ./
COPY agents agents
COPY container/start.sh container/close_network.sh container/check_wall.py ./
# The copies keep the rights they had outside, which may shut out the agents' user.
RUN chmod -R a+rX .
ENV PATH="/opt/factory/.venv/bin:$PATH"
ENTRYPOINT ["/opt/factory/start.sh"]
