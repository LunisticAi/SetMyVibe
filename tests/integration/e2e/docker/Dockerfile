# Live end-to-end image: every agent CLI that setmyvibe drives. Nothing is installed on the developer computer.
# The image installs the current version of each agent on purpose, with the installers of the vendors: the series
# must see what a new release changes. Nothing is pinned, and neither the build nor the run needs a credential.
FROM node:22-bookworm
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/
ENV HOME=/home/smv \
    PATH=/home/smv/.local/bin:/home/smv/.npm-global/bin:$PATH \
    NPM_CONFIG_PREFIX=/home/smv/.npm-global \
    UV_PROJECT_ENVIRONMENT=/home/smv/venv \
    UV_CACHE_DIR=/home/smv/.cache/uv \
    UV_LINK_MODE=copy \
    PYTEST_ADDOPTS="-p no:cacheprovider"
RUN mkdir -p /home/smv && uv python install 3.14
RUN npm install --global @anthropic-ai/claude-code @openai/codex opencode-ai @earendil-works/pi-coding-agent @github/copilot cline \
    && npm cache clean --force
RUN curl -fsSL https://antigravity.google/cli/install.sh -o /tmp/install.sh && bash /tmp/install.sh </dev/null && rm /tmp/install.sh
RUN curl -fsSL https://cli.kiro.dev/install -o /tmp/install.sh && bash /tmp/install.sh </dev/null && rm /tmp/install.sh
RUN curl -fsSL https://junie.jetbrains.com/install.sh -o /tmp/install.sh && bash /tmp/install.sh </dev/null && rm /tmp/install.sh
RUN curl -fsSL https://ampcode.com/install.sh -o /tmp/install.sh && bash /tmp/install.sh </dev/null && rm /tmp/install.sh
RUN curl -fsSL https://cursor.com/install -o /tmp/install.sh && bash /tmp/install.sh </dev/null && rm /tmp/install.sh
# The Devin installer ends with "devin setup", which asks for a login and exits 1 after the binary is in place.
RUN curl -fsSL https://cli.devin.ai/install.sh -o /tmp/install.sh && (bash /tmp/install.sh </dev/null || test -x /home/smv/.local/bin/devin) && rm /tmp/install.sh
# The tests run as the UID of the caller: only the folders that uv writes are opened to every user.
# A recursive chmod would copy every agent install into one more layer and double the image size.
RUN rm -rf /home/smv/.npm /home/smv/.cache/uv && mkdir -p /home/smv/venv /home/smv/.cache/uv \
    && chmod a+rwx /home/smv /home/smv/venv /home/smv/.cache /home/smv/.cache/uv
