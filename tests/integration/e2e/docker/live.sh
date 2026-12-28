#!/bin/sh
# Runs the live end-to-end series inside the agents image. Extra arguments go to pytest.
# The Stackemic source must be next to the repository, as for a local uv sync.
# The image installs the current version of each agent on purpose, with the installers of the vendors, and needs no
# credential. A checkout can store a token in .git/config: an empty file hides it from the container.
set -eu
root=$(cd "$(dirname "$0")/../../../.." && pwd)
stackemic=$(cd "$root/../Stackemic" && pwd)
docker build -t setmyvibe-agents "$root/tests/integration/e2e/docker"
hide_src=""
hide_stackemic=""
if [ -f "$root/.git/config" ]; then hide_src=/dev/null:/src/.git/config:ro; fi
if [ -f "$stackemic/.git/config" ]; then hide_stackemic=/dev/null:/Stackemic/.git/config:ro; fi
exec docker run --rm --user "$(id -u):$(id -g)" -v "$root:/src" -v "$stackemic:/Stackemic" \
  ${hide_src:+-v "$hide_src"} ${hide_stackemic:+-v "$hide_stackemic"} -w /src -e SETMYVIBE_LIVE=1 \
  setmyvibe-agents sh -c 'uv sync --frozen && uv run pytest tests/integration/e2e -q --no-cov -rs "$@"' sh "$@"
