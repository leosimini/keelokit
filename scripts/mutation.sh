#!/usr/bin/env bash
# MUT-1 for Keelokit's own code: mutation scores of the critical areas in .keelokit/critical.toml (the
# guard and the doctor), with mutmut; exits non-zero when one is under `mutation_break`. How it scopes
# the run (coverage-picked tests per mutant, --sample) is in scripts/mutation.py's docstring.
#
#   scripts/mutation.sh                     every area, every mutant (hours: the suites take minutes)
#   scripts/mutation.sh --sample 20         one mutant in 20 (what the weekly CI job runs)
#   scripts/mutation.sh --area guard --report reports/mutation
#
# The generated projects' scripts/mutation.sh (Stryker, TypeScript) is template/scripts/mutation.sh.
set -euo pipefail
# An exported GIT_DIR (a git hook, a person debugging one) would reach the tests the copy runs, which run git
# in throwaway repos, and make them act on that repository (ESC-470, as verify.sh's ESC-090).
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_PREFIX GIT_NAMESPACE
cd "$(git rev-parse --show-toplevel)"
command -v uv >/dev/null || { echo "scripts/mutation.sh needs uv (https://docs.astral.sh/uv/)" >&2; exit 2; }
# --python: the sample depends on the tokenizer, so one Python, the weekly job's (scripts/mutation.py, ESC-475).
# --no-cache: mutmut 2.5.1 is built from source, and a built wheel left in a cache (another job's) would be reused
# unchecked; everything comes fresh from the index (ESC-501).
# --no-config: no uv.toml or [tool.uv] of the checkout chooses the index, the wheels or the versions (ESC-496).
# -I: neither scripts/ nor the environment's PYTHONPATH puts a module of the checkout before the ones it imports (ESC-490).
# The interpreter by its path, found among the system's from /: uv would otherwise take a .venv in the repo root
# (or above) for --python 3.12, layering its .pth files on every process and running its bin/python (ESC-499).
python=$(cd / && uv python find --no-config --no-project --system 3.12 2>/dev/null) && [ -n "$python" ] \
  || { echo "scripts/mutation.sh needs a system Python 3.12 (the weekly job sets one up)" >&2; exit 2; }
exec uv run --quiet --no-project --no-config --no-cache --python "$python" --with mutmut==2.5.1 --with coverage==7.17.5 python3 -I scripts/mutation.py "$@"
