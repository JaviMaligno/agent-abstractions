# Agent sandbox image: one per condition (aa-actual:<cond>).
# Build context (made by aa.runner.build_image): a temp dir holding the variant
# tree as `variant/`. Runs as the non-root `node` user so Claude Code accepts
# `--permission-mode bypassPermissions` (Review Focus #3).
FROM node:24.18.1-bookworm
RUN corepack enable && apt-get update \
 && apt-get install -y --no-install-recommends git python3 build-essential ripgrep \
 && rm -rf /var/lib/apt/lists/*
RUN npm i -g @anthropic-ai/claude-code@2.1.289 @openai/codex@0.159.3
ARG COND
LABEL aa.cond=$COND
COPY --chown=node:node variant/ /work/actual/
USER node
WORKDIR /work/actual
# The eslint devDependencies are installed in all four images (configured only in
# AL/APL) so the environments differ only by the patches.
RUN yarn install --immutable \
 && (cd packages/loot-core && yarn add -D eslint@9 @typescript-eslint/parser@8 typescript-eslint@8 --mode=skip-build || true)
RUN git config --global user.email agent@local && git config --global user.name agent
