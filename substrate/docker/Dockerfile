# Agent sandbox image: one per condition (aa-actual:<cond>).
# Build context (made by aa.runner.build_image): a temp dir holding the variant
# tree as `variant/`. Runs as the non-root `node` user so Claude Code accepts
# `--permission-mode bypassPermissions` (Review Focus #3).
#
# Stage `cli` (Node + agent CLIs, no repository) is also built alone as `aa-cli`
# (aa.runner.build_cli_image) for the memorisation probe, which must not see
# any Actual tree.
FROM node:24.18.1-bookworm AS cli
RUN corepack enable && apt-get update \
 && apt-get install -y --no-install-recommends git python3 build-essential ripgrep \
 && rm -rf /var/lib/apt/lists/*
RUN npm i -g @anthropic-ai/claude-code@2.1.289 @openai/codex@0.159.3
USER node
RUN git config --global user.email agent@local && git config --global user.name agent
WORKDIR /home/node

FROM cli AS actual
ARG COND
LABEL aa.cond=$COND
USER root
COPY --chown=node:node variant/ /work/actual/
USER node
WORKDIR /work/actual
# The eslint devDependencies are installed in all four images, with the same
# pinned versions (configured only in AL/APL), so the environments differ only
# by the patches. A failure here must fail the build; the version check proves
# the binary is resolvable from loot-core.
RUN yarn install --immutable \
 && cd packages/loot-core \
 && yarn add -D eslint@9.39.5 @typescript-eslint/parser@8.71.0 typescript-eslint@8.71.0 --mode=skip-build \
 && yarn eslint --version
