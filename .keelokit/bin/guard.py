#!/usr/bin/env python3
"""One guard for two callers, so humans and agents hit the same wall.

    python3 .keelokit/bin/guard.py --claude          Claude Code PreToolUse hook (JSON on stdin)
    python3 .keelokit/bin/guard.py git-pre-commit    git pre-commit hook

Exit 2 blocks (Claude shows stderr to the agent); exit 1 blocks a git commit. Claude Code lets a
call through on any exit but 2, so for Claude the guard ends in exactly 0 or 2: an unknown mode,
hook input it can't read or a check that fails all block, with the reason on stderr.
Rules enforced: SEC-1, SEC-2, QA-2, QA-4, DB-1, AGENT-1, REL-1 (.keelokit/harness/rules.toml).
The ledger's corrections (backlog/ledger-corrections.toml) are the human's like guard-allow.toml: agents
may not write the file nor run `ledger.py backfill --accept` (docs/ledger.md, "Corrections file"). Who approves
them is the `[ledger.approval]` table of .keelokit/state.toml, the person's too: agents may not change it, and
only when the trunk's committed table delegates the approval may an agent run `backfill --accept --delegated
<run>` (with the run's verdicts in .keelokit/ledger-reviews/<run>.json) and commit the rows it wrote.
.keelokit/guard-allow.toml may also let QA-4's patterns into exact files (HARN-003): a rule's own tests hold what it
forbids. Both callers read the file only through git objects that hash to their names (no replace ref, no rewritten
loose object).

It is a speed bump for agents, not a sandbox: a determined shell (variables, eval, scripts)
can get around pattern checks. CI and the git hooks are the backstop.
"""
import sys

if sys.version_info < (3, 11):
    print(f"Keelokit guard needs Python 3.11+ (found {sys.version.split()[0]}); it is off.", file=sys.stderr)
    sys.exit(1)  # non-blocking: Claude shows the message, the tool call proceeds

import datetime as dt  # noqa: E402
import functools  # noqa: E402
import fnmatch  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import posixpath  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import stat  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import tomllib  # noqa: E402
from pathlib import Path  # noqa: E402


def root_of(argv: list[str]) -> Path:
    """The project this runs on: `--root DIR`, first on the command line, or the one this file sits in. The plugin's
    hooks run their own copy with `--root <project>` (hooks/trusted.py, HARN-004)."""
    if argv[1:2] == ["--root"] and len(argv) > 2:
        root = Path(argv[2]).resolve()
        del argv[1:3]
        return root
    return Path(__file__).resolve().parents[2]


ROOT = root_of(sys.argv)

PLUGIN_MODE = ROOT != Path(__file__).resolve().parents[2]  # run with --root: by the plugin's hooks (HARN-004)
# Variables that point git at another repository, or at programs to run: none comes from the session's environment.
GIT_SCRUB = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_EXEC_PATH", "GIT_CONFIG", "GIT_SSH",
             "GIT_SSH_COMMAND", "GIT_ASKPASS", "GIT_EXTERNAL_DIFF", "GIT_PAGER", "GIT_EDITOR")


def harden_git(hooks_off: bool) -> None:
    """HARN-004 (ESC-271, ESC-280): run by the plugin's hooks, every git call of this copy reads no repository the
    project ships (a directory with HEAD, config, objects/ and refs/ is not a bare repository to it), runs no
    transport helper (ext::), no lazy fetch, no fsmonitor, prompts for nothing, and fires no git hook. git
    reads GIT_CONFIG_* as `-c`, above every config file."""
    for key in GIT_SCRUB:
        os.environ.pop(key, None)
    config = {"safe.bareRepository": "explicit", "protocol.ext.allow": "never", "protocol.file.allow": "always",
              "core.fsmonitor": "false"}
    if hooks_off:
        config["core.hooksPath"] = os.devnull
    try:
        n = max(int(os.environ.get("GIT_CONFIG_COUNT") or 0), 0)
    except ValueError:
        n = 0
    for key, value in config.items():
        os.environ[f"GIT_CONFIG_KEY_{n}"] = key
        os.environ[f"GIT_CONFIG_VALUE_{n}"] = value
        n += 1
    os.environ["GIT_CONFIG_COUNT"] = str(n)
    os.environ.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_PROTOCOL_FROM_USER="0")


def git_dir_problem() -> str | None:
    """Why git must not run for ROOT, or None: the repository git finds has its git dir inside ROOT but is not
    ROOT/.git (a directory the repo ships, read as a repository by a git too old for safe.bareRepository)."""
    try:
        out = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=ROOT, capture_output=True, text=True,
                             timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    found, root = Path(out.stdout.strip()).resolve(), ROOT.resolve()
    if found == root / ".git" or root not in (found, *found.parents):
        return None
    return (f"git reads {found} as this project's repository, a directory inside it that is not its .git, so "
            f"Keelokit runs no git here")


if PLUGIN_MODE:
    harden_git(True)
ENV_OK = {".env.example", ".env.ci"}
# ESC-276: Claude Code lets a call through when the hook outlives its timeout, so the guard bounds what it reads and
# how long its git calls take, and blocks when a bound is hit (hooks/hooks.json gives the hook more than GIT_SECONDS).
MAX_DATA = 1 << 20
GIT_SECONDS = 30
_GIT_DEADLINE = time.monotonic() + GIT_SECONDS


class GuardLimit(Exception):
    """A bound the guard keeps was hit: the call is blocked."""


def read_data(path: Path) -> bytes:
    """A data file's bytes, read without blocking and at most MAX_DATA of them. OSError as reading would raise it (a
    missing file); GuardLimit for a FIFO, a device or a file over the bound."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise GuardLimit(f"{rel_shown(path)} is not a regular file")
        data = os.read(fd, MAX_DATA + 1)
        if len(data) > MAX_DATA or st.st_size > MAX_DATA:
            raise GuardLimit(f"{rel_shown(path)} is over {MAX_DATA >> 20} MB")
        while chunk := os.read(fd, MAX_DATA):  # a short read: the rest, still within the bound
            data += chunk
            if len(data) > MAX_DATA:
                raise GuardLimit(f"{rel_shown(path)} is over {MAX_DATA >> 20} MB")
        return data
    finally:
        os.close(fd)


def rel_shown(path: Path) -> str:
    try:
        return Path(path).relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def git_run(*args: str, stdin: bytes | None = None, limit: int | None = None) -> subprocess.CompletedProcess:
    """A git call of the Claude hook: within what is left of GIT_SECONDS, and its output within MAX_DATA (or the
    limit given)."""
    left = _GIT_DEADLINE - time.monotonic()
    if left <= 0:
        raise GuardLimit(f"its git calls took more than {GIT_SECONDS}s")
    try:
        out = subprocess.run(["git", *ARGV_PINS, *args], cwd=ROOT, capture_output=True, timeout=left, input=stdin)
    except subprocess.TimeoutExpired:
        raise GuardLimit(f"its git calls took more than {GIT_SECONDS}s") from None
    if len(out.stdout) > (limit or MAX_DATA):
        raise GuardLimit(f"`git {' '.join(args)}` gave more than {(limit or MAX_DATA) >> 20} MB")
    return out


SECRETS = [
    (r"AKIA[0-9A-Z]{16}", "AWS access key"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (r"\bgh[pousr]_[A-Za-z0-9]{30,}", "GitHub token"),
    (r"\bgithub_pat_[A-Za-z0-9_]{40,}", "GitHub token"),
    (r"\bxox[baprs]-[A-Za-z0-9-]{10,}", "Slack token"),
    (r"\b[sr]k_live_[A-Za-z0-9]{16,}", "Stripe live key"),
    (r"\bsk-ant-[A-Za-z0-9_-]{20,}", "Anthropic API key"),
    (r"\bsk-(proj-)?[A-Za-z0-9_-]{32,}", "OpenAI-style API key"),
    (r"\bAIza[0-9A-Za-z_-]{35}", "Google API key"),
    (r"\bnpm_[A-Za-z0-9]{36}\b", "package registry token"),
    (r"\bglpat-[A-Za-z0-9_-]{20,}", "GitLab token"),
    (r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{16,}", "JWT"),
    (r"\bAccountKey=[A-Za-z0-9+/]{40,}={0,2}", "Azure storage key"),
]
# A password in a URL is a secret unless, as a whole, it is a reference to a variable (HARN-020):
# `${NAME}`, `$NAME` or `${{ ctx.name }}`. A literal, alone or mixed with a reference, still is.
# The alternatives of a password's tokens are disjoint (a closed `${{ … }}`, an unclosed `${{` taken as text,
# a `$` not followed by `{{`, a character that is no `$`), so a failing match can't backtrack through two ways of reading one text.
# ESC-279: an expression is at most EXPR characters, the same bound in the token and in the look-ahead that tells a
# closed one from an unclosed one, so each `${{` costs a bounded look and a password is read in linear time (an
# unbounded look-ahead made every `${{` scan to the end of the line: quadratic, minutes on 100 KB).
EXPR = 200
URL_PASSWORD = (rf"(?P<pw>(?:\$\{{\{{[^}}\n]{{0,{EXPR}}}\}}\}}|\$\{{\{{(?![^}}\n]{{0,{EXPR}}}\}}\}})|\$(?!\{{\{{)"
                rf"|[^/\s@$])+)")
URL_SECRETS = [
    (rf"https?://[^/\s:@]+:{URL_PASSWORD}@github\.com", "credentials in a git URL"),
    # A DB URL with a password, unless it points at this machine (local/dev/CI values).
    (rf"\b(postgres(ql)?|mysql|mongodb(\+srv)?|redis)://[^/\s:@]+:{URL_PASSWORD}@(?!(localhost|127\.0\.0\.1|postgres|db)[:/])",
     "database URL with a password"),
]
# A bare `$NAME` counts only in capitals (`$uperSecret1` is a password); in braces any identifier does.
REFERENCE = re.compile(r"\$\{[A-Za-z_]\w*\}|\$[A-Z_][A-Z0-9_]*"
                       r"|\$\{\{\s*(?:secrets|env|vars|inputs|github|matrix|needs|steps|job|runner)\.[\w.-]+\s*\}\}")
TAMPER = [
    (r"\b(it|test|describe)\.(skip|only|todo)\s*\(", "a skipped or focused test"),
    (r"(?<![\w.])x(it|test|describe)\s*\(", "a disabled test"),
    (r"eslint-disable", "an eslint-disable comment"),
    (r"@ts-(ignore|nocheck)", "a @ts-ignore / @ts-nocheck"),
    # Every spelling of an always-true value (LOG-202): true, True, ${{ true }}, each bare or quoted.
    (r"continue-on-error:\s*(?i:['\"]?(?:true\b|\$\{\{\s*true\s*\}\}))", "continue-on-error in CI"),
]
# git's own options come before the subcommand, and -C, -c and these long ones take the next word
# as their value (`git -C dir commit -n`). A value may be quoted ('' by now) or hold `\ `.
GIT_VALUE = r"(?:\\.|[^\s\\])+"
# ESC-279: an option that takes the next word is never also read as a bare `-word` (the look-ahead), so each option
# has one reading and a command that doesn't match fails in linear time (`git -C -C -C …` took minutes).
GIT_TAKES = r"(?:[Cc]|-(?:git-dir|work-tree|namespace|config-env|attr-source))"  # after the option's first dash
GIT = rf"\bgit(?:\s+(?:-{GIT_TAKES}\s+|-(?!{GIT_TAKES}(?:\s|$))){GIT_VALUE})*?\s+"
# The rest of that git command: up to a shell separator, or `--`, after which come paths.
# A redirection (`2>&1`, `>>`) is read through, as one token (possessive: one reading), so a flag after it is still
# this command's (ESC-300).
GIT_ARGS = r"(?:(?!\s--(?![^\s;&|]))(?:[<>]++&?+|[^|;&\n<>]))*"
# A short-option bundle ends at the token's end (-nm"msg" is emptied to -nm'').
BUNDLE_END = r"(?![^\s;&|<>()])"
GIT_NO_HOOKS = [
    # git takes any unambiguous prefix of a long option: --no-veri(f) is --no-verify.
    # The first `git` of a line is enough (what follows a later one follows it too): atomic, so a line with many
    # `git`s and no flag fails in linear time (ESC-279).
    (r"(?m)^(?>.*?\bgit\b).*\s--no-veri(fy?)?(?![\w-])", "QA-2: never bypass git hooks"),
    # A short-option bundle skips hooks when -n is one of its letters: flags that take no value
    # (as in `git commit -h`), then n, then maybe one option whose value is the rest (-nm"msg").
    # In -uno or -mn the n is a value, not -n.
    (rf"{GIT}commit\b{GIT_ARGS}\s-[aeiopqsvz]*n[aeinopqsvz]*([FmcCtSuU]\S*)?{BUNDLE_END}",
     "QA-2: `commit -n` skips the git hooks"),
    (r"(?i)keelokit\.allowtamper", "QA-4: only a human may allow a skipped test or silenced check"),
    # Config names are case-insensitive: core.hookspath is core.hooksPath.
    (rf"(?i){GIT}(?:-c\s+|--config-env[=\s]\s*)core\.hookspath\b", "QA-2: don't override the hooks path"),
    # Reading it (--get, --get-all) is no change (ESC-301).
    (rf"(?i){GIT}config\b(?![^\n|;&]*\s--get(?:-all|-regexp)?\b){GIT_ARGS}\bcore\.hookspath\b",
     "QA-2: the hooks path is set by the project's install step; ask a human to change it"),
    # -f bundled with push's no-value flags (-uf, -vf; -o takes the rest as its value), --force and
    # every --force-… but -with-lease, and --mirror, which force-updates, in any prefix git accepts.
    (rf"{GIT}push\b{GIT_ARGS}\s(-[46dnquv]*f[46dfnquv]*(o\S*)?{BUNDLE_END}|--force(?!-w)(-[\w-]*)?(?![\w-])"
     r"|--m(i(r(r(or?)?)?)?)?(?![\w-]))", "QA-2: no force-push (use --force-with-lease on your own branch)"),
    (rf"{GIT}push\b{GIT_ARGS}\s\+[\w./:@$-]+", "QA-2: `+ref` is a force-push"),
]
WRITE_CMD = re.compile(r"(>>?|\btee\b|\bcp\b|\binstall\b|\bmv\b|\bsed\s+-i|\bperl\s+-[a-z]*i|\btruncate\b|\brm\b|\btouch\b|\bln\b|\bdd\b)")


def unquoted(cmd: str) -> str:
    """The command with quoted strings emptied, so a commit message or a grep pattern that
    merely mentions `--no-verify` or `fly deploy` doesn't trip the guard. A backslash outside quotes escapes the next
    character (`\\'` starts no quoted string, HARN-032)."""
    return re.sub(r"\\.|'[^']*'|\"(?:\\.|[^\"\\])*\"", lambda m: m[0] if m[0][0] == "\\" else "''", cmd,
                  flags=re.S)


def is_env_file(path: str) -> bool:
    name = Path(path).name
    if name in ENV_OK or name.endswith(".example"):
        return False
    return name.startswith(".env") or name.endswith(".env") or name == ".envrc"


def repo_rel(path: str) -> Path | None:
    p = Path(path)
    if not p.is_absolute():
        return p
    try:
        return p.resolve().relative_to(ROOT)
    except ValueError:
        return None


def applied_migration(path: str) -> bool:
    rel = repo_rel(path)
    if rel is None or "prisma/migrations/" not in rel.as_posix() or rel.name == "migration_lock.toml":
        return False
    return git_run("cat-file", "-e", f"origin/main:{rel.as_posix()}").returncode == 0


def secret_in(text: str) -> str | None:
    if label := next((label for pattern, label in SECRETS if re.search(pattern, text)), None):
        return label
    for pattern, label in URL_SECRETS:
        for m in re.finditer(pattern, text):  # every URL: a reference one doesn't vouch for the next
            if not REFERENCE.fullmatch(m["pw"]):
                return label
    return None


# --- The registry of paths SEC-1, SEC-2 (HARN-020) and QA-4 (HARN-003) let through ------------------
# .keelokit/guard-allow.toml: [[allow]] entries with rule, path or glob, reason, approver, expires.
# BOUNDS: the doctor (bin/doctor.py, check_guard_allow) keeps its own copy of everything between
# here and "end of the bounds"; change both together (a test compares them).
REGISTRY = ".keelokit/guard-allow.toml"
ALLOW_RULES = ("SEC-1", "SEC-2", "QA-4")  # QA-4: exact paths only (HARN-003), a rule's own tests
WILDCARDS = "*?["  # a path has none of these; a glob has `*` and `?` only (no `[` or `]`)


def _plain(value: object) -> bool:
    """A non-empty text without control characters (NUL included)."""
    return isinstance(value, str) and bool(value.strip()) and not any(ord(c) < 32 or ord(c) == 127 for c in value)


def _components(value: str) -> list[str] | None:
    """The parts of a repo-relative POSIX path, or None: absolute, `./`, `..`, `//`, trailing `/`, `\\`."""
    parts = value.split("/")
    if "\\" in value or any(p in ("", ".", "..") for p in parts):
        return None
    return parts


def allow_problem(entry: object, today: dt.date | None = None) -> str | None:
    """Why an [[allow]] entry is not active (invalid, unbounded or expired), or None when it is."""
    if not isinstance(entry, dict):
        return "is not a table"
    if entry.get("rule") not in ALLOW_RULES:
        return "rule is SEC-1, SEC-2 or QA-4"
    if not _plain(entry.get("reason")) or not _plain(entry.get("approver")):
        return "needs a reason and an approver"
    path, glob = entry.get("path"), entry.get("glob")
    if (path is None) == (glob is None):
        return "needs exactly one of path or glob"
    if entry["rule"] == "QA-4" and glob is not None:
        return "a QA-4 entry names one file with path (no glob)"
    if path is not None:
        parts = _components(path) if _plain(path) else None
        if parts is None or any(c in path for c in WILDCARDS):
            return "path is a file relative to the repo root: no leading / or ./, no .., no wildcards, no trailing /"
    else:
        parts = _components(glob) if _plain(glob) else None
        if parts is None or len(parts) < 2 or "**" in glob or any(c in "[]" for c in glob) \
                or any(c in WILDCARDS for d in parts[:-1] for c in d):
            return "glob is directory/pattern: a literal directory, only * and ? in the file name, no **, no .., no [ or ]"
        if len(re.sub(r"[*?]", "", parts[-1])) < 2:
            return "glob's file name needs at least two literal characters"
    expires = entry.get("expires")
    if expires is not None and expires != "permanent":
        if isinstance(expires, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires):
            try:
                expires = dt.date.fromisoformat(expires)
            except ValueError:
                return "expires is a date (YYYY-MM-DD) or permanent"
        if not isinstance(expires, dt.date) or isinstance(expires, dt.datetime):
            return "expires is a date (YYYY-MM-DD) or permanent"
        if expires < (today or dt.date.today()):
            return f"expired on {expires}"
    return None


def allow_matches(entry: dict, rel: str) -> bool:
    """Whether a repo-relative POSIX path is the entry's path, or a file directly in its glob's directory."""
    if "path" in entry:
        return rel == entry["path"]
    directory, _, name = entry["glob"].rpartition("/")
    return posixpath.dirname(rel) == directory and fnmatch.fnmatchcase(posixpath.basename(rel), name)
# --- end of the bounds -----------------------------------------------------------------------------


def active_allowed(text: str | bytes | None) -> list[dict]:
    """The active entries of a registry's text; any parse or type error means no entries."""
    try:
        if text is None:
            return []
        data = tomllib.loads(text.decode("utf-8") if isinstance(text, bytes) else text)
        entries = data.get("allow")
        return [e for e in entries if allow_problem(e) is None] if isinstance(entries, list) else []
    except Exception:  # bad TOML or bytes, a directory, anything: nothing is allowed
        return []


def committed_registry() -> list[dict]:
    """The registry as of the last commit: what the Claude hook honours, so a write an agent slips past
    the shell check exempts nothing until a human commits it. No registry there means no entries. Read only through
    objects that hash to their names (HARN-003): no rewritten loose object or replace ref forges an entry."""
    return active_allowed(head_blob(REGISTRY))


def rel_posix(path: str) -> str | None:
    """The repo-relative POSIX spelling of a path (absolute ones inside the repo count), or None."""
    rel = repo_rel(path)
    if rel is None:
        return None
    norm = posixpath.normpath(rel.as_posix())
    return None if norm == ".." or norm.startswith("../") else norm


def allowed(entries: list[dict], rule: str, path: str) -> bool:
    rel = rel_posix(path) if path else None
    return rel is not None and any(e["rule"] == rule and allow_matches(e, rel) for e in entries)


def is_registry(path: str) -> bool:
    return bool(path) and rel_posix(path) == REGISTRY


# head_blob reads HEAD's commit and the trees down to the file whole, to hash them: a long commit message or a root
# directory of tens of thousands of entries passes MAX_DATA, so they get a bound of their own. The file itself stays
# within MAX_DATA: it is parsed on every call, and tens of MB of TOML would outrun Claude Code's hook timeout.
HEAD_OBJECTS_DATA = 64 << 20
# A file whose objects don't hash to their names reads as this: unreadable, so it exempts nothing.
FORGED = b"\xff forged object"


# `-c` settings every git call of the git-hook paths starts with (main() fills it): on the command line they come after
# every other source, GIT_CONFIG_PARAMETERS included (breaker round 8: environment settings came before a person's or
# an alias's `-c`).
ARGV_PINS: list[str] = []


def plain_git(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    """A git call of the pre-commit hook (no deadline, no size limit: a person is at the terminal)."""
    return subprocess.run(["git", *ARGV_PINS, *args], cwd=ROOT, capture_output=True, input=stdin)


def head_blob(path: str) -> bytes | None:
    """The file at `path` in HEAD (the Claude hook's read), only when every object from HEAD's commit down to its blob
    hashes to its name and names the next one: an agent that rewrites a loose object in place (same name, other
    content) or plants a forged tree gets FORGED, never its text (HARN-003). None when there is no HEAD or no such
    file."""
    parts = path.split("/")
    revs = ["HEAD^{commit}", "HEAD^{tree}"] + [f"HEAD:{'/'.join(parts[:i])}" for i in range(1, len(parts) + 1)]
    oids = []
    for rev in revs:  # each a fixed spelling that starts with HEAD
        out = git_run("rev-parse", "--verify", "-q", rev)
        if out.returncode != 0:  # no HEAD, or no such file in it
            return None if rev != "HEAD^{tree}" else FORGED
        oids.append(out.stdout.decode("ascii", "replace").strip())
    algo = git_run("rev-parse", "--show-object-format").stdout.decode("ascii", "replace").strip() or "sha1"
    if algo not in ("sha1", "sha256"):
        return FORGED
    batch = git_run("cat-file", "--batch", stdin="".join(f"{o}\n" for o in oids).encode(), limit=HEAD_OBJECTS_DATA)
    if batch.returncode != 0:
        return FORGED
    data, objects = batch.stdout, []
    for oid in oids:
        head, nl, data = data.partition(b"\n")
        fields = head.decode("ascii", "replace").split(" ")
        if not nl or len(fields) != 3 or fields[0] != oid or not fields[2].isdigit():
            return FORGED
        size = int(fields[2])
        if fields[1] == "blob" and size > MAX_DATA:  # parsed on every call: past the bound, every call blocks (ESC-276)
            raise GuardLimit(f"{path} as of HEAD is over {MAX_DATA >> 20} MB")
        body, data = data[:size], data[size + 1:]
        if len(body) != size or hashlib.new(algo, f"{fields[1]} {size}\0".encode() + body).hexdigest() != oid:
            return FORGED
        objects.append((fields[1], body))
    kinds = ["commit"] + ["tree"] * len(parts) + ["blob"]
    if [k for k, _ in objects] != kinds or not objects[0][1].startswith(f"tree {oids[1]}\n".encode()):
        return FORGED
    for i, name in enumerate(parts):  # each tree names the next object
        if tree_entry(objects[i + 1][1], name, len(oids[0]) // 2) != oids[i + 2]:
            return FORGED
    return objects[-1][1]


def tree_entry(tree: bytes, name: str, width: int) -> str | None:
    """The object name a raw tree gives an entry, or None."""
    want, i = name.encode("utf-8", "surrogateescape"), 0
    while i < len(tree):
        space, nul = tree.find(b" ", i), tree.find(b"\0", i)
        if space < 0 or nul < space or nul + 1 + width > len(tree):
            return None
        if tree[space + 1:nul] == want:
            return tree[nul + 1:nul + 1 + width].hex()
        i = nul + 1 + width
    return None


def lexical_rel(path: str) -> str | None:
    """The repo-relative POSIX path as typed, no symlink inside the repository resolved (HARN-032), or None when one of
    its components there is a symlink or it leaves the repository. An absolute path is read from where it first enters
    the repository, so a root reached through a link outside it (macOS's /var) still counts; a relative one is read
    from the root. `..` is applied only after the component before it was found to be no symlink."""
    p = Path(path)
    tail: tuple[str, ...] | None = p.parts
    if p.is_absolute():
        root, tail = ROOT.resolve(), None
        try:
            for i in range(1, len(p.parts) + 1):
                if Path(*p.parts[:i]).resolve() == root:
                    tail = p.parts[i:]
                    break
        except (OSError, RuntimeError):
            return None
        if tail is None:
            return None
    cur: list[str] = []
    for part in tail:
        if part in ("", "."):
            continue
        if part == "..":
            if not cur:
                return None
            cur.pop()
            continue
        cur.append(part)
        try:
            if (ROOT / Path(*cur)).is_symlink():
                return None
        except OSError:
            return None
    return "/".join(cur) or None


def qa4_allowed(entries: list[dict], path: str) -> bool:
    """Whether QA-4's patterns may go into this path (HARN-003): an active QA-4 entry of the registry names it, as
    typed and as really written alike (no symlink inside the repository leads in or out, by an absolute path too:
    HARN-032), and it is no hard link (writing it would write another file)."""
    if not path or not entries:
        return False
    names = {lexical_rel(path), real_rel(path)}
    if None in names or len(names) != 1:
        return False
    try:
        real = ((ROOT / path) if not Path(path).is_absolute() else Path(path)).resolve()
        if real.exists() and (not real.is_file() or real.stat().st_nlink > 1):
            return False
    except (OSError, RuntimeError):
        return False
    name = names.pop()
    return any(e["rule"] == "QA-4" and e.get("path") == name for e in entries)


CORRECTIONS = "backlog/ledger-corrections.toml"
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
CORRECTIONS_WHY = (f"QA-4: {CORRECTIONS} holds the ledger's approved corrections and is the human's: propose rows "
                   "with `ledger.py backfill --propose` or `ledger.py correct`; a person accepts them in their terminal")
ACCEPT_WHY = ("QA-4: `ledger.py backfill --accept` approves ledger corrections and is a person's, in their own "
              "terminal: propose the rows and ask in chat")


def protected_why(target: str) -> str | None:
    """Why a write to this path (or to a file of that name, once the shell may be elsewhere) is the human's: the
    registry, git's own config and hooks, the plugin's code. The corrections file has its own, narrower reading of a
    command (corrections_write)."""
    if target and (is_registry(target) or Path(target).name == Path(REGISTRY).name):
        return REGISTRY_WHY
    if target and git_internal(target):
        return GIT_INTERNALS_WHY
    if target and in_plugin(target.lstrip(">")):
        return PLUGIN_WHY
    if target and claude_settings(target):
        return SETTINGS_WHY
    if target and hooked(target):
        return HOOKS_ON_WHY
    return None


CORRECTIONS_NAME = Path(CORRECTIONS).name
# Command words that write every file they name, or only their last argument (the destination).
WRITE_ALL = {"tee", "mv", "rm", "truncate", "touch", "shred", "unlink", "patch"}
WRITE_LAST = {"cp", "install", "ln", "rsync", "scp"}
GIT_WRITES = {"checkout", "restore", "mv", "rm", "apply", "reset", "stash"}
INTERPRETERS = re.compile(r"(?:python[0-9.]*|perl|ruby|node|php|deno)")
REDIRECT = re.compile(r"(?<![<>])(?:[0-9]|&)?>{1,2}\|?\s*['\"]?([^\s;&|<>()'\"]+)")
PREFIXES = {"sudo", "env", "nohup", "command", "nice", "time"}


def is_corrections(word: str) -> bool:
    """The word names the corrections file, in any case (a case-insensitive disk writes the same file); an option's
    value counts (`--output=<file>`, `of=<file>`)."""
    value = word.split("=", 1)[-1] if "=" in word else word
    return bool(value) and Path(value).name.lower() == CORRECTIONS_NAME


def corrections_write(cmd: str) -> bool:
    """True when a segment writes the corrections file: a redirect to it, a command that writes the files it names
    (tee, mv, rm, …) or its destination (cp, install, …), `sed -i`/`perl -i` on it, git commands that write the
    work tree (`checkout … -- <file>`, `restore`, `rm`, `--output=<file>`), or inline code (`python3 -c`) that names
    it. A read (`cat <file> 2>/dev/null`, `sed -n`, `find -name`), `git add` or a message that names it passes.
    A command that writes it without naming it (`git checkout feat -- .`, `git apply`) is past this speed bump:
    the pre-commit hook still refuses the commit."""
    return named_write(cmd, CORRECTIONS_NAME)


def named_write(cmd: str, name: str) -> bool:
    """True when a segment writes a file of this name (lowercase), read as corrections_write reads a command."""
    def names_it(word: str) -> bool:
        value = word.split("=", 1)[-1] if "=" in word else word
        return bool(value) and Path(value).name.lower() == name

    for segment in segments(cmd):
        if name not in segment.lower():
            continue
        if any(names_it(t) for t in REDIRECT.findall(segment)):
            return True
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        while words and (words[0] in PREFIXES or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0])):
            words = words[1:]
        if not words:
            continue
        head, args = Path(words[0]).name, words[1:]
        plain = [a for a in args if not a.startswith("-")]
        if head in WRITE_ALL and any(names_it(a) for a in args):
            return True
        if head in WRITE_LAST and plain and names_it(plain[-1]):
            return True
        aliasing = head in ("ln", "link") or (head == "cp" and any(
            a in ("--link", "--symbolic-link") or re.fullmatch(r"-[a-zA-Z]*[ls][a-zA-Z]*", a) for a in args))
        if aliasing and any(names_it(a) for a in args):  # an alias (link, cp -l/-s) of the file is a way to write it
            return True
        if head == "dd" and any(a.startswith("of=") and names_it(a) for a in args):
            return True
        if head in ("sed", "perl") and any(re.fullmatch(r"-[a-zA-Z]*i\S*", a) for a in args) \
                and any(names_it(a) for a in args):
            return True
        if head == "git":
            rest = list(args)
            while rest and rest[0].startswith("-"):
                rest = rest[2:] if rest[0] in ("-C", "-c") else rest[1:]
            sub = rest[0] if rest else ""
            if sub in GIT_WRITES and any(names_it(a) for a in rest[1:]):
                return True
            outputs = [a for a in rest if a.startswith("--output=")] + \
                [rest[i + 1] for i in range(len(rest) - 1) if rest[i] in ("--output", "-o")]
            if any(names_it(o) for o in outputs):
                return True
        if INTERPRETERS.fullmatch(head) and any(a in ("-c", "-e", "-E", "-r") for a in args):
            return True
    return False


# A text command may name the accept command (a message, a PR body) unless its output goes to something that runs it.
TEXT_CMDS = {"git", "gh", "echo", "printf"}
# A path before the command never crosses another `|`, so each `|` is read up to the next one (`\S*` read every `|`
# after each one: quadratic, ESC-279).
RUNS_INPUT = re.compile(r"\|\s*(?:sudo\s+)?(?:[^\s|]*/)?(?:sh|bash|zsh|dash|ksh|script|xargs|tmux|unbuffer|eval|source)\b")


def runs_accept(cmd: str, depth: int = 0) -> bool:
    """True when a segment of the command runs a person's ledger command (accept_problem)."""
    return accept_problem(cmd, depth) is not None


def accept_problem(cmd: str, depth: int = 0) -> str | None:
    """Why the command may not run, when a segment runs `ledger.py backfill --accept` or `ledger.py review
    --reject-sample`: its words as the shell splits them (quotes removed), and the script a shell runs
    (`bash -c "…"`, `eval "…"`). A quoted commit message is an argument, not a script, so naming the command there
    is no run. The one exception: `python3 <path>/ledger.py backfill --accept --delegated <run>`, word for word,
    when the trunk's committed [ledger.approval] delegates and the run's review file holds the verdicts."""
    runs_input = RUNS_INPUT.search(cmd)  # once: per segment, it read the whole command again (ESC-279)
    for segment in segments(cmd):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        delegated = False
        for i, w in enumerate(words):
            if Path(w).name != "ledger.py":
                continue
            rest = words[i + 1:]
            if "review" in rest and any(x.startswith("--reject-sample") for x in rest):
                return REJECT_WHY
            if "backfill" in rest and any(x.startswith("--accept") for x in rest):
                exact = rest[:3] == ["backfill", "--accept", "--delegated"] and len(rest) == 4 and \
                    all(re.fullmatch(r"(?:\S*/)?python[0-9.]*", x) for x in words[:i]) and len(words[:i]) <= 1 \
                    and rel_posix(w) == ".keelokit/bin/ledger.py" and not CHDIR.search(unquoted(cmd))
                if not exact:
                    return ACCEPT_WHY
                if why := delegated_gate(rest[3]):
                    return why
                delegated = True
        if delegated:
            continue
        # A wrapper that runs it from a string (script -c, tmux, xargs, `| sh`): the words as one text, unless the
        # segment only prints text (a commit message, a PR body, an echo) that nothing runs.
        text = words and Path(words[0]).name in TEXT_CMDS and not runs_input
        joined = " ".join(words)
        if words and not text and re.search(r"ledger\.py\b.*\breview\b.*--reject-sample", joined, re.S):
            return REJECT_WHY
        if words and not text and re.search(r"ledger\.py\b.*\bbackfill\b.*--accept", joined, re.S):
            return ACCEPT_WHY
        shell = next((i for i, w in enumerate(words) if Path(w).name in SHELLS), None)
        scripts = [words[i + 1] for i in range(len(words) - 1)
                   if shell is not None and i > shell and re.fullmatch(r"-[a-z]*c[a-z]*", words[i])]
        scripts += words[1:] if words[:1] == ["eval"] else []
        if depth < 3:
            for script in scripts:
                if why := accept_problem(script, depth + 1):
                    return ACCEPT_WHY if why != REJECT_WHY else why
    return None


# ── approval modes (docs/ledger.md, "Approval modes"): the [ledger.approval] table is the person's ──
STATE = ".keelokit/state.toml"
REVIEWS = ".keelokit/ledger-reviews"
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
APPROVAL_WHY = ("QA-4: the [ledger.approval] table of .keelokit/state.toml says who approves the ledger's corrections "
                "and is the person's: ask in chat; they change it and commit with "
                "`git -c keelokit.allowTamper=true commit`")
STATE_SHELL_WHY = ("QA-4: don't write .keelokit/state.toml from the shell: edit it with the Edit tool (its "
                   "[ledger.approval] table is the person's)")
REJECT_WHY = ("QA-4: `ledger.py review --reject-sample` sends a delegated run back and is a person's, in their own "
              "terminal: tell them which sample row is wrong")
DELEGATED_OFF_WHY = ("QA-4: `ledger.py backfill --accept --delegated` needs the trunk's .keelokit/state.toml to "
                     "delegate approval ([ledger.approval] mode = \"delegated\" or \"mixed\", a person's commit); "
                     "otherwise a person accepts the rows in their terminal")


def approval_of(text: str | bytes | None):
    """The `ledger.approval` value of a state.toml text; None when absent or the text is not TOML."""
    try:
        if text is None:
            return None
        data = tomllib.loads(text.decode("utf-8") if isinstance(text, bytes) else text)
    except Exception:  # bad TOML or bytes: no table counts, as ledger.py reads it
        return None
    ledger = data.get("ledger")
    return ledger.get("approval") if isinstance(ledger, dict) else None


def delegates(table) -> bool:
    return isinstance(table, dict) and table.get("mode") in ("delegated", "mixed")


def git_bytes(*args: str) -> bytes | None:
    """stdout of a git call, or None when it fails."""
    out = git_run(*args)
    return out.stdout if out.returncode == 0 else None


def trunk_approval(trunk: str | None = None):
    """The [ledger.approval] table of the trunk's committed state.toml (origin/<trunk>, else the local branch), the
    one ledger.py honours; the trunk is [ledger] trunk, else [harbor] trunk, else main (or the one given)."""
    if trunk is None:
        try:
            trunk = trunk_of(read_data(ROOT / STATE))
        except OSError:
            trunk = "main"
    if trunk.startswith("-") or git_bytes("check-ref-format", f"refs/heads/{trunk}") is None:
        return None
    for ref in (f"refs/remotes/origin/{trunk}", f"refs/heads/{trunk}"):
        sha = git_bytes("rev-parse", "--verify", "-q", f"{ref}^{{commit}}")
        if sha:
            return approval_of(git_bytes("show", f"{sha.decode().strip()}:{STATE}"))
    return None


def review_data(text: str | bytes | None, run: str) -> dict | None:
    """A review file for this run (an object with run and a list of rows), or None when it is not one."""
    try:
        data = json.loads(text.decode("utf-8") if isinstance(text, bytes) else text) if text is not None else None
    except Exception:
        return None
    ok = isinstance(data, dict) and data.get("run") == run and isinstance(data.get("rows"), list)
    return data if ok else None


def review_rows(text: str | bytes | None, run: str) -> list | None:
    """The rows of a review file for this run, or None when it is not one."""
    data = review_data(text, run)
    return data["rows"] if data else None


def verdicts_missing(row) -> bool:
    """True when a review row lacks judge A's or judge B's verdict, or the skeptic's after two yeses."""
    if not isinstance(row, dict):
        return True
    a, b = (row.get(k).get("verdict") if isinstance(row.get(k), dict) else None for k in ("judge_a", "judge_b"))
    if a not in ("yes", "no") or b not in ("yes", "no"):
        return True
    skeptic = row.get("skeptic")
    return a == b == "yes" and not (isinstance(skeptic, dict) and isinstance(skeptic.get("refuted"), bool))


def approved_in(row: dict, rows: list) -> bool:
    """The review rows hold this corrections row (story, commit, kind) approved: decision approved, both judges yes
    and the skeptic's refutation failed."""
    for r in rows:
        if not isinstance(r, dict) or (r.get("story"), r.get("commit"), r.get("kind")) != \
                (row.get("story"), row.get("commit"), row.get("kind")):
            continue
        a, b, s = (r.get(k) if isinstance(r.get(k), dict) else {} for k in ("judge_a", "judge_b", "skeptic"))
        if r.get("decision") == "approved" and a.get("verdict") == b.get("verdict") == "yes" and s.get("refuted") is False:
            return True
    return False


def delegated_gate(run: str) -> str | None:
    """Why an agent may not run `backfill --accept --delegated <run>`, or None: the trunk's committed table
    delegates, and the run's review file in the work tree has every row's verdicts."""
    if not RUN_ID.fullmatch(run):
        return ACCEPT_WHY
    if not delegates(trunk_approval()):
        return DELEGATED_OFF_WHY
    try:
        rows = review_rows(read_data(ROOT / REVIEWS / f"{run}.json"), run)
    except OSError:
        rows = None
    if not rows or any(verdicts_missing(r) for r in rows):
        return (f"QA-4: `backfill --accept --delegated {run}` needs {REVIEWS}/{run}.json with judge A's and judge "
                "B's verdicts for every row, and the skeptic's where both said yes")
    return None


def state_after(tool: str, args: dict, rel: str) -> str | None:
    """The text state.toml would have after this tool call (None: the call cannot be read, so it counts as a
    change)."""
    try:
        current = read_data(ROOT / rel).decode("utf-8")
    except OSError:
        current = ""
    if tool == "Write":
        return args.get("content") if isinstance(args.get("content"), str) else None
    edits = [args] if tool == "Edit" else args.get("edits") if tool == "MultiEdit" else None
    if not isinstance(edits, list):
        return None
    text = current
    for e in edits:
        old, new = (e.get("old_string"), e.get("new_string")) if isinstance(e, dict) else (None, None)
        if not isinstance(old, str) or not isinstance(new, str):
            return None
        if old and old in text:
            text = text.replace(old, new) if e.get("replace_all") else text.replace(old, new, 1)
        elif not old:
            text = new + text
        else:  # the tool may match it another way (quotes normalised): the result is unknown
            return None
    return text


def trunk_of(text: str | bytes | None) -> str:
    """The trunk a state.toml text names ([ledger] trunk, else [harbor] trunk, else main), as ledger.py reads it."""
    try:
        data = tomllib.loads(text.decode("utf-8") if isinstance(text, bytes) else text) if text is not None else {}
    except Exception:
        data = {}
    for table in ("ledger", "harbor"):
        t = data.get(table)
        if isinstance(t, dict) and isinstance(t.get("trunk"), str) and t["trunk"].strip():
            return t["trunk"].strip()
    return "main"


TRUNK_WHY = ("QA-4: that edit of .keelokit/state.toml moves the trunk from {old} to {new}, whose committed "
             "[ledger.approval] differs, and who approves the ledger's corrections is the person's call: ask in chat")


def state_problem(tool: str, args: dict, rel: str) -> str | None:
    """Why this edit of state.toml is the person's: it changes [ledger.approval], or moves the trunk to a branch whose
    committed table differs (the approval is read from the trunk's committed file); None for any other edit."""
    try:
        current = read_data(ROOT / rel).decode("utf-8")
    except OSError:
        current = None
    after = state_after(tool, args, rel)
    if after is None or approval_of(after) != approval_of(current):
        return APPROVAL_WHY
    old, new = trunk_of(current), trunk_of(after)
    if old != new and trunk_approval(old) != trunk_approval(new):
        return TRUNK_WHY.format(old=old, new=new)
    return None


def toml_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def gitleaks_path_regex(entry: dict) -> str:
    """An anchored regex for the entry's path, or its glob (`*` and `?` stay inside one component)."""
    if "path" in entry:
        return "^" + re.escape(entry["path"]) + "$"
    directory, _, name = entry["glob"].rpartition("/")
    out, i = "", 0
    while i < len(name):
        c = name[i]
        i += 1
        if c == "*":
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        else:
            out += re.escape(c)
    return "^" + re.escape(directory) + "/" + out + "$"


def tamper_in(text: str, path: str = "") -> str | None:
    # The harness itself and prose name these patterns; only code and CI config are checked.
    if path.startswith(".keelokit/") or "/.keelokit/" in path or path.endswith(".md"):
        return None
    return next((label for pattern, label in TAMPER if re.search(pattern, text)), None)


REGISTRY_WHY = (f"QA-4: {REGISTRY} lists what SEC-1, SEC-2 and QA-4 let through and is the human's: ask in chat; "
                "they edit it and commit with `git -c keelokit.allowTamper=true commit`")


# A command word that moves the shell: after it a relative path is not relative to the repo root.
# The blanks after a separator are never newlines, which are separators themselves: `\s*` read every run of newlines
# from each one, quadratic on a long command (ESC-279).
CHDIR = re.compile(r"(?:^|[;&|(){\n])[^\S\n]*(?:cd|pushd|popd)\b")
ENV_WHY = "SEC-2: don't write .env files from the shell; edit .env.example, real values go in the secret store"
ENV_OWN_WHY = "SEC-2: .env files are the human's: don't delete, create or link them from the shell; ask in chat"


def segments(cmd: str) -> list[str]:
    """The command split at `&&`, `||`, `;`, `|` and newlines that are outside quotes."""
    out, cur, quote, i = [], "", "", 0
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and quote != "'" and i + 1 < len(cmd):
            cur += cmd[i:i + 2]
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif (c in ";|\n" and not (c == "|" and cur.endswith(">"))) or cmd.startswith("&&", i):  # `>|` (ESC-293)
            out.append(cur)
            cur = ""
            i += 2 if cmd.startswith(("&&", "||"), i) else 1
            continue
        cur += c
        i += 1
    return [*out, cur]


def write_targets(segment: str) -> list[str]:
    """The words of a write command that can name a file, quoted ones included."""
    try:
        words = shlex.split(segment, posix=True)
    except ValueError:
        words = segment.split()
    return [t for w in words if not any(c.isspace() for c in w) for x in w.split(">") if (t := x.strip("(){}"))]


SHELL_TOOLS = ("Bash", "Monitor", "PowerShell")
HARNESS_DIRS = {".keelokit", ".keelokit/bin"}
HARNESS_WHY = ("QA-2: removing or moving .keelokit/ (or its bin/) as a whole turns the guard and the harness off "
               "for this project; that is the person's call")


PWD_FORMS = re.compile(r"^(?:\$PWD|\$\{PWD\}|\$\(pwd\)|`pwd`)(?=/|$)")
HOME_FORMS = re.compile(r"^(?:~|\$HOME|\$\{HOME\})(?=/|$)")


def expand_word(word: str) -> str:
    """The few spellings of a path the guard can expand itself (ESC-286): $PWD, ${PWD}, $(pwd) and `pwd` as the root
    (the hook's shell starts there), ~, $HOME and ${HOME} as the home."""
    word = PWD_FORMS.sub(lambda m: str(ROOT), word)
    return HOME_FORMS.sub(lambda m: os.path.expanduser("~"), word)


def plugin_trees() -> list[str]:
    """Where the plugin's own code lives (ESC-289): the root its hooks run from, and Claude Code's plugin directory."""
    trees = [os.path.join(os.path.expanduser("~"), ".claude", "plugins")]
    if os.environ.get("KEELOKIT_PLUGIN_ROOT"):
        trees.append(os.environ["KEELOKIT_PLUGIN_ROOT"])
    root = os.path.realpath(ROOT)
    # A plugin run from the project itself (`claude --plugin-dir .`, Keelokit's own repo) is the project: its files
    # are the work, not the installed plugin.
    return [tr for tr in map(os.path.realpath, trees)
            if not (root == tr or root.startswith(tr.rstrip("/") + "/") or tr.startswith(root.rstrip("/") + "/"))]


def in_plugin(word: str) -> bool:
    p = expand_word(word)
    if not posixpath.isabs(p):
        p = str(ROOT / p)
    for candidate in {os.path.realpath(p), posixpath.normpath(p)}:
        if any(candidate == tree or candidate.startswith(tree.rstrip("/") + "/") for tree in plugin_trees()):
            return True
    return False


def holds_plugin(word: str) -> bool:
    """The path holds the plugin's code (`rm -rf ~/.claude`): removing or moving it removes the plugin (ESC-294)."""
    p = expand_word(word)
    p = os.path.realpath(p if posixpath.isabs(p) else str(ROOT / p))
    return any(tree.startswith(p.rstrip("/") + "/") for tree in plugin_trees())


PLUGIN_WHY = "QA-2: that is Keelokit's own code (the plugin), which runs the guard: removing or changing it is the person's call"


def harness_rel(word: str) -> str:
    p = posixpath.normpath(expand_word(word))
    if posixpath.isabs(p):
        try:
            return Path(p).resolve().relative_to(ROOT.resolve()).as_posix()
        except (ValueError, OSError):
            return p
    return p


def harness_hit(word: str) -> bool:
    """The word names .keelokit/ or .keelokit/bin/, as itself or as a glob the shell expands to it (ESC-284; a glob
    whose first part starts with a dot, the only kind that matches a dot directory)."""
    rel = harness_rel(word)
    if rel in HARNESS_DIRS or rel.endswith(("/.keelokit", "/.keelokit/bin")):  # any project's, once the shell moved
        return True
    return any(c in word for c in "*?[") and rel.split("/")[0][:1] in (".", "[") and \
        any(fnmatch.fnmatchcase(d, rel) for d in HARNESS_DIRS)


def mv_sources(args: list[str]) -> list[str]:
    """The words mv moves: all but the last, or all of them with -t/--target-directory (ESC-284)."""
    plain, target, i = [], False, 0
    while i < len(args):
        w = args[i]
        if w in ("-t", "--target-directory") or (re.fullmatch(r"-[a-zA-Z]*t", w) is not None):
            target, i = True, i + 2
            continue
        if w.startswith("--target-directory="):
            target = True
        elif not w.startswith("-"):
            plain.append(w)
        i += 1
    return plain if target else plain[:-1]


def chmod_hooked(cmd: str) -> bool:
    """`chmod -x .githooks/pre-commit` while the hooks are on (ESC-291): a hook git can't execute is one it skips."""
    for segment in segments(cmd):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        if words and Path(words[0]).name in ("chmod", "chown", "chgrp", "chattr") and \
                any(hooked(w) for w in words[1:] if not w.startswith("-")):
            return True
    return False


INTERPRETER_REMOVAL = re.compile(r"rmtree|unlink|remove|rename|rmdir|rmSync|rm_rf|rm_r\b|replace|move", re.I)
MARKER_WHY = ("QA-2: ~/.cache/keelokit marks which projects the guard runs in; removing it is the person's call")


def interpreter_removal(cmd: str) -> bool:
    """`python3 -c "shutil.rmtree('.keelokit')"`, `node -e "fs.rmSync('.keelokit')"`: an interpreter told to remove
    or move .keelokit (ESC-296, best effort)."""
    for segment in segments(cmd):
        words = segment.split()
        if words and INTERPRETERS.fullmatch(Path(words[0].strip("'\"")).name) and ".keelokit" in segment and \
                INTERPRETER_REMOVAL.search(segment):
            return True
    return False


def names_marker(cmd: str) -> bool:
    for segment in segments(cmd):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        if any(".cache/keelokit" in posixpath.normpath(expand_word(w)) for w in words):
            return True
    return False


def glob_match(pattern: str, path: str) -> bool:
    """fnmatch, part by part, as the shell globs: a part that starts with a dot is matched only by one that does."""
    pp, tp = pattern.split("/"), path.split("/")
    if len(pp) != len(tp):
        return False
    return all(fnmatch.fnmatchcase(t_, p_) and not (t_.startswith(".") and not p_.startswith(".") and
                                                   any(c in p_ for c in "*?["))
               for p_, t_ in zip(pp, tp))


def covers(word: str, target: str) -> bool:
    """The path the shell will remove or move is the target or holds it: itself, a parent (`rm -rf ~/.cache`,
    `rm -rf .`), or a glob over either (ESC-298)."""
    w = expand_word(word)
    p = posixpath.normpath(w if posixpath.isabs(w) else str(ROOT / w))
    if any(c in w for c in "*?["):
        chain = [target, *[str(x) for x in Path(target).parents]]
        return any(glob_match(p, x) for x in chain)
    for cand in {os.path.realpath(p), p}:
        if target == cand or target.startswith(cand.rstrip("/") + "/"):
            return True
    return False


def marker_dirs() -> list[str]:
    homes = [os.path.expanduser("~")]
    try:
        import pwd
        homes.append(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):
        pass
    return sorted({os.path.realpath(os.path.join(h, ".cache", "keelokit")) for h in homes})


def protected_tree(word: str) -> str | None:
    """Why removing or moving this path is the person's: it is or holds the project's .keelokit, the guard's marker,
    or the plugin's code."""
    if harness_hit(word) or covers(word, os.path.realpath(ROOT / ".keelokit")):
        return HARNESS_WHY
    if any(covers(word, d) for d in marker_dirs()):
        return MARKER_WHY
    if in_plugin(word) or holds_plugin(word):
        return PLUGIN_WHY
    return None


def harness_removal(cmd: str) -> bool:
    """ESC-282, best effort like every shell rule: a command that deletes or moves .keelokit/ or .keelokit/bin/ whole
    (rm, rmdir, git rm, mv as a source, find … -delete/-exec)."""
    for segment in segments(cmd):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        while words and (words[0] in PREFIXES or ("=" in words[0] and not words[0].startswith("-"))):
            words = words[1:]
        if not words:
            continue
        name = Path(words[0]).name
        if name == "git" and any(w in ("switch", "checkout") for w in words) and \
                any(w == "--orphan" or w.startswith("--orphan=") for w in words):
            return True  # an orphan branch empties the tree and HEAD of .keelokit at once (ESC-290)
        if name == "git" and "mv" in words:
            args = mv_sources(words[words.index("mv") + 1:])
        elif name == "git" and "rm" in words:
            args = words[words.index("rm") + 1:]
        elif name in ("rm", "rmdir", "unlink", "shred", "trash"):
            args = words[1:]
        elif name == "mv":
            args = mv_sources(words[1:])
        elif name == "find" and any(w in ("-delete", "-exec", "-execdir", "-ok") for w in words):
            args = words[1:]
        else:
            continue
        if any(protected_tree(w) for w in args if not w.startswith("-")):
            return True
    return False


def dequoted(cmd: str) -> str:
    """The command as the shell reads its words: quotes joined and backslashes removed, so `'--no-verify'` and
    `--no-ver""ify` read as the flag they are (ESC-283); a word that holds a blank (a message, a script) is kept only as
    '', so a quoted message that mentions a flag is still not one."""
    out = []
    for segment in segments(cmd):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        out.append(" ".join("''" if not w or any(c.isspace() for c in w) else w for w in words))
    return " ; ".join(out)


ALIAS_BYPASS = re.compile(r"(?:^|\s)(?:--no-veri(?:fy?)?|-[a-zA-Z]*n[a-zA-Z]*)(?=\s|$)|hookspath", re.I)


def alias_bypass(cmd: str) -> bool:
    """`git -c alias.c='commit --no-verify' c`: an alias defined on the command line whose value skips the hooks."""
    for segment in segments(cmd):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            continue
        for w in words:
            if w.lower().startswith("alias.") and "=" in w and ALIAS_BYPASS.search(w.split("=", 1)[1]):
                return True
    return False


def shell_scripts(words: list[str]) -> list[str]:
    """The scripts a command line hands to a shell (`bash -c "…"`, `script -c "…"`), to eval, or to env's -S."""
    shell = next((i for i, w in enumerate(words) if Path(w).name in SHELLS | {"script", "su"}), None)
    scripts = [words[i + 1] for i in range(len(words) - 1)
               if shell is not None and i > shell and re.fullmatch(r"-[a-z]*c[a-z]*", words[i])]
    env = next((i for i, w in enumerate(words) if Path(w).name == "env"), None)
    for i, w in enumerate(words):
        if env is None or i <= env:
            continue
        if w in ("-S", "--split-string") and i + 1 < len(words):
            scripts.append(words[i + 1])
        elif m := re.fullmatch(r"--split-string=(.*)|-[a-zA-Z0-9]*S(.+)", w, re.S):
            scripts.append(m.group(1) if m.group(1) is not None else m.group(2))
    if words[:1] == ["eval"]:
        scripts.append(" ".join(words[1:]))
    return scripts


CONFIG_ENV = re.compile(r"(?i)^GIT_CONFIG_(?:KEY_\d+|PARAMETERS)=.*(?:core\.hookspath|include\.|includeif\.)")


SHELL_KEY_WHY = ("QA-4: a git config key spelled through the shell ($…, `…`) can't be checked (HARN-032); spell the "
                 "key out")


def config_problem(cmd: str) -> str | None:
    """ESC-287: what a git config change says, wherever it is made (`-c k=v`, `git config k v`, GIT_CONFIG_* in the
    environment): the hooks path, an include (a file that can set it), an alias that skips the hooks, a `+` push
    refspec (a force-push)."""
    for segment in segments(cmd):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        pairs = []
        for i, w in enumerate(words):
            if CONFIG_ENV.match(w) or (w.lower().startswith("git_config_") and "hookspath" in w.lower()):
                return "QA-2: don't override the hooks path (through git's config environment either)"
            if re.match(r"(?i)GIT_CONFIG_(?:KEY_\d+|PARAMETERS)=.*[$`]", w):
                return SHELL_KEY_WHY
            if re.match(r"(?i)GIT_CONFIG_(?:KEY_\d+|PARAMETERS)=", w) and \
                    re.search(r"(?i)keelokit\.allowtamper", re.sub(r"[\\'\"\s]", "", w)):
                return "QA-4: only a human may allow a skipped test or silenced check (through git's config environment either)"
            if w in ("-c", "--config-env") and i + 1 < len(words):
                pairs.append(words[i + 1].partition("=")[::2])
            elif w.startswith("--config-env="):
                pairs.append(w[len("--config-env="):].partition("=")[::2])
        if "config" in words and any(Path(w).name == "git" for w in words[:words.index("config")]) and \
                not any(w in ("--get", "--get-all", "--get-regexp", "--list", "-l") for w in words):
            rest = [w for w in words[words.index("config") + 1:] if not w.startswith("-")]
            if rest:
                pairs.append((rest[0], rest[1] if len(rest) > 1 else ""))
        if "config" in words and any(w in ("--remove-section", "--rename-section") for w in words):
            section = next((w for w in words[words.index("config") + 1:] if not w.startswith("-")), "")
            if section.lower() == "core":
                return "QA-2: the hooks path is the person's to set (removing [core] removes it)"
        for key, value in pairs:
            k = key.lower()
            if any(c in k for c in "$`"):
                return SHELL_KEY_WHY
            if k == "core.hookspath":
                return "QA-2: the hooks path is the person's to set"
            if k.startswith(("include.", "includeif.")):
                return "QA-2: a config include can change the hooks path; ask the person"
            if k.startswith("alias.") and ALIAS_BYPASS.search(value):
                return "QA-2: never bypass git hooks (an alias that skips them is the same bypass)"
            if re.fullmatch(r"remote\..+\.push", k) and value.strip().startswith("+"):
                return "QA-2: no force-push (a `+` refspec is one)"
            if re.fullmatch(r"remote\..+\.mirror", k) and value.strip().lower() in ("true", "yes", "on", "1", ""):
                return "QA-2: no force-push (a mirror remote force-updates every ref)"
    return None


ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(\+?)=(.*)", re.S)
OPENERS = re.compile(r"^(?:\$\(|[<>]\(|[({`!])+")  # what may come before a command inside a word: `(`, `$(`, `<(`
DECLARERS = {"export", "declare", "typeset", "local", "readonly"}
ENV_RUNNERS = {"env", "sudo", "doas"}  # read NAME=value arguments themselves, before the command they run
ENV_TAKES = {"-u", "--unset", "-C", "--chdir", "-g", "-h", "-p", "-U"}  # their options that take the next word
# The git commands that run the project's hooks (pre-commit, commit-msg, pre-push …), by name or as git-core's git-<name>.
HOOKED_GIT = {"commit", "merge", "am", "rebase", "cherry-pick", "revert", "pull", "push"}
CONFIG_FILE_VARS = {"GIT_CONFIG", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "HOME", "XDG_CONFIG_HOME"}
NO_CONFIG_OK = {"GIT_CONFIG", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"}  # these may name /dev/null: no config at all
RUN_VARS = {"BASH_ENV", "GIT_EXEC_PATH"}
CONFIG_FILE_WHY = ("QA-4: a git command here that runs the project's hooks reads its config from a file the environment "
                   "names (GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM, GIT_CONFIG, HOME, XDG_CONFIG_HOME): which config git "
                   "reads is the person's; run it without that (a /dev/null file is fine)")
SEARCH_PATH_WHY = ("QA-2: a git command here that runs the project's hooks gets another program or library search path "
                   "(PATH not only appended to, LD_*, DYLD_*, BASH_ENV, GIT_EXEC_PATH), so its hooks could "
                   "run something other than the project's guard; append to PATH (PATH=$PATH:dir) or ask the person")


GIT_OPTION_TAKES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source",
                    "--exec-path", "--super-prefix", "--list-cmds"}


def runs_hooked_git(segment: str, depth: int = 0) -> bool:
    """A command of this segment, or a script it hands a shell, is a git command that runs the project's hooks: a word
    that is `git` (as the shell joins it: `"git"`, `g''it`; a default `${G:-git}` read as its word) whose own subcommand,
    its first word that is no option, is one of HOOKED_GIT; or git-<one of them>. A word holding a blank is another
    command's argument (`pytest -k "git and merge"`), unless a shell runs it as a script; a later word that is no
    subcommand (`git log --grep commit`) runs no hook."""
    try:
        words = [w for w in shlex.split(segment, posix=True) if not any(c.isspace() for c in w)]
    except ValueError:
        words = re.sub(r"[\\'\"]", "", unquoted(segment)).split()
    def parts(word: str) -> list[str]:
        return [Path(t.lstrip("-")).name for t in re.split(r"[^\w./-]+", word) if t.strip("-")]
    i = 0
    while i < len(words):
        names = parts(words[i])
        if any(n.startswith("git-") and n[4:] in HOOKED_GIT for n in names):
            return True
        i += 1
        if "git" in names:
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in GIT_OPTION_TAKES else 1
            if i < len(words) and any(n in HOOKED_GIT for n in parts(words[i])):
                return True
    if depth < 3:
        try:
            scripts = shell_scripts(shlex.split(segment, posix=True))
        except ValueError:
            scripts = []
        return any(runs_hooked_git(seg, depth + 1) for script in scripts for seg in segments(script))
    return False


def appends_path(op: str, value: str) -> bool:
    """PATH set to the session's with directories after it: nothing it held is shadowed, and no empty or relative
    entry makes the current directory one."""
    if op == "+":
        added = value[1:] if value.startswith(":") else None
    else:
        added = next((value[len(p):] for p in ("$PATH:", "${PATH}:") if value.startswith(p)), None)
        if value in ("$PATH", "${PATH}"):
            return True
    # An entry is absolute, under the home, or an expansion (`$(go env GOPATH)/bin`, `$GOBIN`); never empty or bare
    # relative, which name the current directory.
    return added is not None and all(e.startswith(("/", "~/", "$")) and e not in ("$PATH", "${PATH}")
                                     for e in added.split(":"))


def risky_assignment(name: str, op: str, value: str | None) -> str | None:
    """Why setting this variable for a hook-running git is refused (value None: set by a loop or unset), or None."""
    if name in CONFIG_FILE_VARS and not (name in NO_CONFIG_OK and value == os.devnull):
        return CONFIG_FILE_WHY
    if (name == "PATH" and (value is None or not appends_path(op, value))) or name in RUN_VARS or \
            name.startswith(("LD_", "DYLD_")):  # PYTHON*: every hook runs `python3 -I` (round 4)
        return SEARCH_PATH_WHY
    return None


def assignment_words(segment: str) -> list[str]:
    """The segment's words as the shell reads them, openers (`(`, `$(`, `<(`) dropped, each one that is no assignment to
    the shell (its NAME= quoted, as in a commit message: `-m "PATH=x"`) emptied of its `=`. Names are read from the
    words with quoted text emptied, values from the words as the shell joins them."""
    try:
        words, bare = shlex.split(segment, posix=True), shlex.split(unquoted(segment), posix=True)
    except ValueError:
        return [OPENERS.sub("", w) for w in segment.split()]
    if len(words) != len(bare):  # no pairing: every word is read as unquoted (toward refusing)
        bare = words
    return [OPENERS.sub("", w) if ASSIGNMENT.fullmatch(OPENERS.sub("", b)) else w.replace("=", " ")
            for w, b in zip(words, bare)]


HEREDOC_START = re.compile(r"<<(-?)[^\S\n]*(['\"]?)([\w.-]+)\2")
# Words before a command that leave its assignments lasting as they are: reserved words, a brace group, and the
# builtins that run the rest as a command of this shell.
LEADING = {"{", "}", "(", ")", "then", "do", "else", "elif", "if", "while", "until", "!", "time", "builtin", "command",
           "eval"}
FUNCTION_DEF = re.compile(r"(?:^|[\s;&|(){}])(?:function\s+[\w.-]+|[\w.-]+\s*\(\s*\))")


def without_heredoc_bodies(cmd: str) -> str:
    """The command with each heredoc's body dropped (a document or a file it writes), unless a shell or eval reads
    it as a script: then the body joins the line that feeds it."""
    out: list[list[str]] = []
    lines, i = cmd.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        out.append([line])
        i += 1
        starts = list(HEREDOC_START.finditer(line))
        # A shell or eval before the first start reads every body of the line as its script (stricter, never looser).
        to_shell = bool(starts) and any(Path(w).name in SHELLS | {"eval", "source", "."}
                                        for w in line[:starts[0].start()].split())
        for m in starts:
            end = m.group(3)
            while i < len(lines) and (lines[i].lstrip("\t") if m.group(1) else lines[i]) != end:
                if to_shell:  # the script is that command's: one segment with it (stricter, never looser)
                    out[-1].append(lines[i])
                i += 1
            i += 1
    return "\n".join(" ".join(parts) for parts in out)


REDIRECTION = re.compile(r"^[0-9&]*(?:<<<|<<|>>|<>|>\||[<>])&?")
BUILT_WHY = ("QA-2: a setting whose name the shell builds ($…, `…`) can't be checked on a line that runs git's hooks "
             "(HARN-032); spell it out")


def no_command(words: list[str]) -> bool:
    """The segment's words, its assignments aside, run no command: only redirections and words that may expand to
    nothing (`PATH=x >/dev/null`, `PATH=x $EMPTY`), so the assignments last."""
    rest, skip = [], False
    for w in words:
        if skip:
            skip = False
        elif ASSIGNMENT.fullmatch(w):
            continue
        elif m := REDIRECTION.match(w):
            skip = m.end() == len(w)  # the operator alone: its target is the next word
        else:
            rest.append(w)
    return all("$" in w or "`" in w for w in rest)


def env_arguments(segment: str) -> list[tuple[str, str, str]]:
    """The NAME=value arguments env, sudo or doas reads itself, quoted or not (`env "PATH=x" git commit`)."""
    try:
        raw = shlex.split(segment, posix=True)
    except ValueError:
        return []
    found, j = [], next((k for k, w in enumerate(raw) if Path(OPENERS.sub("", w)).name in ENV_RUNNERS), len(raw))
    while (j := j + 1) < len(raw) and (raw[j].startswith("-") or "=" in raw[j]):
        if m := ASSIGNMENT.fullmatch(raw[j]):
            found.append(m.groups())
        elif raw[j] in ENV_TAKES:
            j += 1
    return found


def built_setting(segment: str) -> str | None:
    """A setting the shell builds whole on a line that runs git's hooks: a non-literal argument where env, sudo or doas
    reads NAME=value, of export/declare/typeset/readonly/local, or of eval (a command substitution aside: `eval
    "$(ssh-agent -s)"` runs a program's output, as a script does)."""
    try:
        raw = [OPENERS.sub("", w) if not w.startswith("$(") else w for w in shlex.split(segment, posix=True)]
    except ValueError:
        return None
    built = re.compile(r"[$`]")
    lead = 0
    # By index (re-slicing per word is quadratic); a word the opener strip emptied (a standalone `!`, `{`, `(`) leads too.
    while lead < len(raw) and (raw[lead] == "" or raw[lead] in LEADING - {"eval"}):
        lead += 1
    raw = raw[lead:]
    if raw[:1] == ["eval"]:
        return BUILT_WHY if any(built.search(w) and not re.fullmatch(r"\$\(.*\)", w, re.S) for w in raw[1:]) else None
    if raw[:1] and raw[0] in DECLARERS:
        return BUILT_WHY if any(built.search(w) and not ASSIGNMENT.fullmatch(w) for w in raw[1:]) else None
    k = next((k for k, w in enumerate(raw) if Path(w).name in ENV_RUNNERS), None)
    if k is not None:
        j = k
        while (j := j + 1) < len(raw) and (raw[j].startswith("-") or "=" in raw[j] or built.search(raw[j])):
            if built.search(raw[j]) and not ASSIGNMENT.fullmatch(raw[j]):
                return BUILT_WHY
            if raw[j] in ENV_TAKES:
                j += 1
    return None


def env_problem(cmd: str) -> str | None:
    """HARN-032: a git command that runs the project's hooks, run with a config file git reads set through the
    environment (GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM, GIT_CONFIG, a HOME or XDG_CONFIG_HOME) or with another place
    to find its hooks' programs (PATH other than appended to with absolute entries, `unset PATH`, Python's, the dynamic
    loader's or bash's settings, GIT_EXEC_PATH). A NAME=value word anywhere in a segment counts for that segment (a
    prefix, after env, nice or sudo, in a case branch, a process substitution); one that outlives its segment (alone in
    it after reserved words, a brace group, eval, builtin or command; after export or declare; a for or select loop's
    variable; anything once `set -a` ran) counts for every later segment too, and on a line that defines a function
    any setting counts. A
    word whose NAME= is quoted (a message) is no assignment; a heredoc's body is text unless a shell reads it; a script
    a shell runs is checked as its own command. Each segment is read once: linear in the command."""
    cmd = without_heredoc_bodies(cmd)
    parts = segments(cmd)
    hooked = [runs_hooked_git(seg) for seg in parts]
    later = [False] * (len(parts) + 1)
    for i in range(len(parts) - 1, -1, -1):
        later[i] = later[i + 1] or hooked[i]
    if not later[0]:
        return None
    defines = bool(FUNCTION_DEF.search(unquoted(cmd)))  # a function's body runs wherever the line calls it
    allexport = False
    for i, segment in enumerate(parts):
        if why := built_setting(segment) if later[i] else None:
            return why
        words = assignment_words(segment)
        lead = 0
        while lead < len(words) and words[lead] in LEADING:  # by index: re-slicing per word is quadratic
            lead += 1
        words = words[lead:]
        if words[:2] == ["set", "-a"] or words[:3] == ["set", "-o", "allexport"]:
            allexport = True
        found = [m.groups() for w in words if (m := ASSIGNMENT.fullmatch(w))]
        found += env_arguments(segment)
        lasting = allexport or (bool(words) and (words[0] in DECLARERS or no_command(words)))
        if words[:1] == ["let"] or re.match(r"\s*(?:(?:then|do|else|!|\{)\s+)*\(\(", segment):
            found += [(n, "", None) for n in re.findall(r"[A-Za-z_]\w*", segment)]  # arithmetic: any value
            lasting = True
        if words[:1] in (["for"], ["select"]) and len(words) > 1 and re.fullmatch(r"[A-Za-z_]\w*", words[1]):
            found.append((words[1], "", None))
            lasting = True
        if words[:1] == ["unset"] and "PATH" in words[1:]:
            found.append(("PATH", "", None))
            lasting = True
        for name, op, value in found:
            if (why := risky_assignment(name, op, value)) and (hooked[i] or defines or (lasting and later[i + 1])):
                return why
    return None


HOOKED_FILES = {".keelokit/bin/guard.py", ".keelokit/bin/ledger.py"}  # what the template's .githooks run
HOOKS_ON_WHY = ("QA-2: the person turned the git hooks on (core.hooksPath .githooks): changing or removing the hooks, "
                "or the guard and ledger they run, is theirs to do")
_hooks_on: list[bool] = []


def hooks_on() -> bool:
    """The person set core.hooksPath to the project's .githooks (read once per call)."""
    if not _hooks_on:  # the person's files, not the /dev/null this copy runs git with (harden_git)
        out = git_bytes("config", "--local", "--get", "core.hooksPath") or \
            git_bytes("config", "--global", "--get", "core.hooksPath") or b""
        value = out.decode("utf-8", "replace").strip()
        _hooks_on.append(bool(value) and harness_rel(value if posixpath.isabs(value) else value) in (".githooks",))
    return _hooks_on[0]


def hooked(target: str) -> bool:
    """ESC-291: a hook in .githooks, or a script the hooks run, while the person has the hooks on."""
    rel = harness_rel(target.lstrip(">"))
    return (rel == ".githooks" or rel.startswith(".githooks/") or rel in HOOKED_FILES) and hooks_on()


SETTINGS_FILE = re.compile(r"(?:^|/)\.claude/settings(?:\.local)?\.json$")
SETTINGS_WHY = ("QA-2: Claude Code's settings decide whether Keelokit's hooks and plugin run; turning them off is the "
                "person's call")


def claude_settings(target: str) -> bool:
    """Claude Code's settings by the name given, or by what it reaches through a link (round 9 of HARN-032: a directory
    link to .claude, or a link to the file, gave the settings another name)."""
    word = expand_word(target.lstrip(">"))
    if SETTINGS_FILE.search(posixpath.normpath(word)):
        return True
    try:
        real = ((ROOT / word) if not os.path.isabs(word) else Path(word)).resolve()
        if SETTINGS_FILE.search(real.as_posix()):
            return True
        if real.is_file():
            for known in (ROOT / ".claude/settings.json", ROOT / ".claude/settings.local.json",
                          Path(os.path.expanduser("~")) / ".claude/settings.json"):
                if known.is_file() and os.path.samefile(real, known):
                    return True
    except (OSError, RuntimeError, ValueError):
        return False
    return False


# What git reads to find its repository, its config or its programs, and what the hooks' loader or bash read (HARN-032).
SETTINGS_GIT_ENV = {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_EXEC_PATH", "GIT_CEILING_DIRECTORIES",
                    "GIT_DISCOVERY_ACROSS_FILESYSTEM", "GIT_EXTERNAL_DIFF", "GIT_ATTR_SOURCE"}
SETTINGS_ENV_KEY = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:')


def settings_env_risky(key: str) -> bool:
    """An `env` key of Claude Code's settings that would change what the hooks run or what git reads, in any case
    (Windows reads environment names in any case, Git for Windows with it: `git_dir` is GIT_DIR there)."""
    key = key.upper()
    return key in ("PATH", "SHELL", "BASH_ENV") or key in SETTINGS_GIT_ENV or \
        key.startswith(("PYTHON", "CLAUDE_", "GIT_CONFIG", "LD_", "DYLD_"))


def turns_hooks_off(text: str) -> bool:
    """Settings that turn hooks or the plugin off, or change what the hooks' shell finds or git reads (an `env` PATH,
    GIT_*), read as
    JSON when they parse (escaped keys included, ESC-300), else as text."""
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        data = None
    if isinstance(data, dict):
        env = data.get("env") if isinstance(data.get("env"), dict) else {}
        plugins = data.get("enabledPlugins") if isinstance(data.get("enabledPlugins"), dict) else {}
        return bool(data.get("disableAllHooks")) or any("keelokit" in str(k).lower() and v is not True
                                                         for k, v in plugins.items()) or \
            any(settings_env_risky(str(k)) for k in env)
    keys = (json_unescape(k) for k in SETTINGS_ENV_KEY.findall(text))  # text a lenient reader may still take
    return "disableAllHooks" in text or ("enabledPlugins" in text and "keelokit" in text.lower()) or \
        any(settings_env_risky(k) for k in keys)


def json_unescape(key: str) -> str:
    try:
        return json.loads(f'"{key}"')
    except ValueError:
        return key


def plugin_command(cmd: str) -> bool:
    """`claude plugin disable|uninstall|remove keelokit` (ESC-294)."""
    for segment in segments(cmd):
        words = segment.split()
        if Path(words[0]).name == "claude" if words else False:
            if any(w in ("plugin", "plugins") for w in words) and \
                    any(w in ("disable", "uninstall", "remove", "rm") for w in words) and \
                    any("keelokit" in w.lower() for w in words):
                return True
    return False


GIT_INTERNALS_WHY = "QA-2: .git/config and .git/hooks decide which git hooks run; changing them is the person's call"


def git_internal(target: str) -> bool:
    rel = harness_rel(target.lstrip(">"))
    return rel in (".git/config", ".git/config.worktree", ".git/hooks") or rel.startswith(".git/hooks/") or \
        re.fullmatch(r"\.git/worktrees/[^/]+/config(?:\.worktree)?", rel) is not None


def seeds_env(segment: str) -> bool:
    """`cp <repo>/.env….example <dest>`: setting up a local .env from the repo's own example (ESC-288: only a
    repo-relative `.env*.example`, never an example from elsewhere)."""
    m = re.match(r"\s*cp\s+(?:-\w+\s+)*(\S+\.example)\s+\S+\s*$", segment)
    if not m:
        return False
    src = m.group(1)
    name = posixpath.basename(src)
    return not posixpath.isabs(src) and ".." not in src.split("/") and name.startswith(".env") and \
        not src.startswith(("~", "$"))


PS_REMOVE = {"remove-item", "ri", "rm", "del", "erase", "rd", "rmdir", "clear-content", "clc"}
PS_MOVE = {"move-item", "mi", "mv", "move", "rename-item", "ren", "rni"}
PS_WRITE = {"set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni", "tee-object", "tee"}
PS_COPY = {"copy-item", "cp", "copy", "cpi"}


def ps_path(word: str) -> str:
    word = word.replace("\\", "/")
    return re.sub(r"(?i)^\$(?:env:USERPROFILE|env:HOME|HOME)(?=/|$)", "~", word)


PS_READ = {"get-content", "gc", "cat", "type", "get-childitem", "gci", "ls", "dir", "test-path", "select-string", "sls",
           "get-item", "gi", "resolve-path", "rvpa"}


def ps_protected(word: str) -> str | None:
    w = ps_path(word)
    rel = harness_rel(w)
    if rel == ".keelokit" or rel.startswith(".keelokit/"):
        return HARNESS_WHY
    if why := protected_tree(w):
        return why
    if posixpath.basename(rel).startswith(".env"):
        return ENV_WHY
    if git_internal(w):
        return GIT_INTERNALS_WHY
    if claude_settings(w):
        return SETTINGS_WHY
    return None


def powershell_problem(cmd: str) -> str | None:
    """ESC-299, ESC-301: for the PowerShell tool, any command but a read-only cmdlet that names a protected path
    (.keelokit, .env*, git's config and hooks, Claude Code's settings, the plugin, the marker) is refused: simple and
    conservative, since the guard doesn't parse PowerShell."""
    for stmt in re.split(r"[;|\n]", cmd):
        lexer = shlex.shlex(stmt, posix=True)
        lexer.whitespace_split, lexer.escape = True, ""  # a backslash is a path separator to PowerShell
        try:
            words = list(lexer)
        except ValueError:
            words = stmt.split()
        if not words or words[0].lower() in PS_READ:
            continue
        for w in words[1:]:
            if not w.startswith("-") and (why := ps_protected(w)):
                return why
    return None


HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")


def strip_message_heredocs(cmd: str) -> str:
    """The body of a heredoc given to `git commit` or `git tag` is a message, not commands: dropped before the rules
    read the command (ESC-301), the line that starts it kept."""
    lines, out, i = cmd.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = HEREDOC.search(line)
        if m and re.search(r"\bgit\b.*\b(?:commit|tag)\b", line[:m.start()]):
            end = m.group(2)
            while i < len(lines) and lines[i].strip("\t") != end:
                i += 1
            i += 1 if i < len(lines) else 0
            out.append(end)
    return "\n".join(out)


def bash_problem(cmd: str, allow: list[dict] | None = None, depth: int = 0) -> str | None:
    cmd = re.sub(r"\\\r?\n", " ", cmd)  # a line continuation is a blank to the shell (ESC-293)
    cmd = strip_message_heredocs(cmd)
    allow = committed_registry() if allow is None else allow
    bare = unquoted(cmd)
    if CHDIR.search(bare):
        allow = []  # no registered path is let through once the shell may be elsewhere
    for pattern in (rf"(?i){GIT}(?:-c\s+|--config-env[=\s]\s*)['\"]?keelokit\.allowtamper",
                    rf"(?i){GIT}config\b{GIT_ARGS}['\"]?keelokit\.allowtamper"):
        if re.search(pattern, cmd):  # quoted spellings, which `bare` has emptied
            return "QA-4: only a human may allow a skipped test or silenced check"
    words_read = dequoted(cmd)
    for pattern, why in GIT_NO_HOOKS:
        if re.search(pattern, bare) or re.search(pattern, words_read):
            return why
    if alias_bypass(cmd):
        return "QA-2: never bypass git hooks (an alias that skips them is the same bypass)"
    if why := config_problem(cmd):
        return why
    if why := env_problem(cmd):
        return why
    if depth < 3:  # ESC-287: the script a shell or eval runs is checked as a command of its own
        for segment in segments(cmd):
            try:
                inner = shell_scripts(shlex.split(segment, posix=True))
            except ValueError:
                inner = []
            for script in inner:
                if why := bash_problem(script, allow, depth + 1):
                    return why
    if harness_removal(cmd) or interpreter_removal(cmd):
        return HARNESS_WHY
    if names_marker(cmd):
        return MARKER_WHY
    if plugin_command(cmd):
        return PLUGIN_WHY
    if chmod_hooked(cmd):
        return HOOKS_ON_WHY
    if why := accept_problem(cmd):
        return why
    if corrections_write(cmd):
        return CORRECTIONS_WHY
    if named_write(cmd, Path(STATE).name):
        return STATE_SHELL_WHY
    for segment in re.split(r"&&|\|\||;|(?<!>)\|", bare):
        words = segment.split()
        if not words:
            continue
        deploy = re.search(r"\b(fly|flyctl)\s+deploy\b", segment)
        if deploy and not re.search(r"(--config|-c)[=\s]+\S*staging\S*", segment):
            return "AGENT-1/REL-1: only staging deploys (--config …staging…); production goes out from a vX.Y.Z tag through CI, and is the human's call"
        if re.search(r"\b(eas|eas-cli)\s+submit\b", segment):
            return "AGENT-1: store submissions are the human's call — ask in chat"
        # Copying the repo's own example to create a local .env is setup, not a secret.
        if seeds_env(segment):
            continue
        if WRITE_CMD.search(segment):
            try:
                targets = shlex.split(segment, posix=True)
            except ValueError:
                targets = words
            if why := next((w for t in targets if (w := protected_why(t.lstrip(">")))), None):
                return why
            if any(is_env_file(t.lstrip(">")) and not allowed(allow, "SEC-2", t.lstrip(">")) for t in targets):
                if re.match(r"\s*(rm|touch|ln)\b", segment) and not re.search(r">", segment):  # LOG-3
                    return "SEC-2: .env files are the human's: don't delete, create or link them from the shell; ask in chat"
                return "SEC-2: don't write .env files from the shell; edit .env.example, real values go in the secret store"
            if any(applied_migration(t) for t in targets if "prisma/migrations/" in t):
                return "DB-1: that migration is already on origin/main; create a new one"
    # The same targets, read from the command as typed: a quoted one is a target too.
    for segment in segments(cmd):
        if not WRITE_CMD.search(unquoted(segment)) or seeds_env(segment):
            continue
        targets = write_targets(segment)
        if why := next((w for t in targets if (w := protected_why(t))), None):
            return why
        if any(is_env_file(t) and not allowed(allow, "SEC-2", t) for t in targets):
            return ENV_OWN_WHY if re.match(r"\s*(rm|touch|ln)\b", segment) and ">" not in segment else ENV_WHY
    if secret_in(cmd):
        return f"SEC-1: the command contains a {secret_in(cmd)}"
    return None


def edit_payload(tool: str, args: dict) -> tuple[str, list[str]]:
    """(path, each piece of new text) for every file-editing tool; a MultiEdit's edits one by one."""
    path = args.get("file_path") or args.get("notebook_path") or ""
    parts = [args.get("content"), args.get("new_string"), args.get("new_source")]
    parts += [e.get("new_string") for e in args.get("edits", []) if isinstance(e, dict)]
    return path, [p for p in parts if isinstance(p, str) and p]


def real_rel(path: str) -> str | None:
    """The repo-relative POSIX path a tool really writes: symlinks resolved, a relative path taken from the root,
    and a hard link to a protected file read as that file (the same inode)."""
    try:
        real = ((ROOT / path) if not Path(path).is_absolute() else Path(path)).resolve()
        if real.is_file():
            for protected in (STATE, CORRECTIONS, REGISTRY):
                target = ROOT / protected
                if target.is_file() and os.path.samefile(real, target):
                    return protected
        norm = real.relative_to(ROOT.resolve()).as_posix()
    except (OSError, ValueError, RuntimeError):
        return None
    return norm


def settings_risks(text: str) -> set[tuple]:
    """What in Claude Code's settings turns hooks or the plugin off or changes what the hooks run or git reads: each
    counted `env` entry with its value, disableAllHooks, a keelokit plugin not enabled. Text that is no strict JSON is
    read for the keys it names (a lenient reader may still take it)."""
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        data = None
    if isinstance(data, dict):
        env = data.get("env") if isinstance(data.get("env"), dict) else {}
        plugins = data.get("enabledPlugins") if isinstance(data.get("enabledPlugins"), dict) else {}
        return ({("env", str(k), json.dumps(v)) for k, v in env.items() if settings_env_risky(str(k))}
                | ({("disableAllHooks",)} if data.get("disableAllHooks") else set())
                | {("plugin", str(k), json.dumps(v)) for k, v in plugins.items() if "keelokit" in str(k).lower() and v is not True})
    found = {("env", k) for k in (json_unescape(k) for k in SETTINGS_ENV_KEY.findall(text)) if settings_env_risky(k)}
    if "disableAllHooks" in text:
        found.add(("disableAllHooks",))
    if "enabledPlugins" in text and "keelokit" in text.lower():
        found.add(("plugin",))
    return found


def settings_change_problem(tool: str, args: dict, path: str, parts: list[str]) -> bool:
    """A call that adds or changes what counts in Claude Code's settings (settings_risks), judged as the whole file it
    leaves against the file as it is (rounds 6 and 9: each new piece alone is no JSON, and a counted key the person
    already has must not refuse every other edit). A call whose result can't be read counts as a change; one that only
    removes what counts is fine."""
    if tool not in ("Write", "Edit", "MultiEdit"):
        return any(turns_hooks_off(x) for x in parts)
    try:
        current = read_data((ROOT / expand_word(path)) if not os.path.isabs(path) else Path(expand_word(path))).decode(
            "utf-8", "replace")
    except OSError:
        current = ""
    after = state_after(tool, args, expand_word(path))
    return after is None or not settings_risks(after) <= settings_risks(current)


def tool_problem(tool: str, args: dict) -> str | None:
    allow = committed_registry()
    if tool in SHELL_TOOLS:  # ESC-285: every tool that runs a shell command, not only Bash
        if tool == "PowerShell" and (why := powershell_problem(args.get("command", ""))):
            return why
        return bash_problem(args.get("command", ""), allow)
    path, parts = edit_payload(tool, args)
    if path and (git_internal(path) or (real_rel(path) or "").startswith((".git/hooks/",)) or real_rel(path) == ".git/config"):
        return GIT_INTERNALS_WHY
    if path and in_plugin(path):
        return PLUGIN_WHY
    if path and claude_settings(path) and settings_change_problem(tool, args, path, parts):
        return SETTINGS_WHY
    if path and hooked(path):
        return HOOKS_ON_WHY
    names = {n for n in (rel_posix(path), real_rel(path)) if n} if path else set()
    if REGISTRY in names:
        return REGISTRY_WHY
    if CORRECTIONS in {n.lower() for n in names}:
        return CORRECTIONS_WHY
    if STATE in {n.lower() for n in names} and (why := state_problem(tool, args, STATE)):
        return why
    if path and is_env_file(path) and not allowed(allow, "SEC-2", path):
        return "SEC-2: real values go in the secret store; edit .env.example instead"
    if path and applied_migration(path):
        return "DB-1: this migration is already on origin/main; create a new one"
    # Each piece on its own, and the pieces run together: a key split over two edits is whole in the file.
    for text in [] if allowed(allow, "SEC-1", path) else [*parts, "".join(parts)]:
        if label := secret_in(text):
            return f"SEC-1: looks like a {label}; reference it from the secret store"
    for text in parts:
        if (label := tamper_in(text, path)) and not qa4_allowed(allow, path):
            return f"QA-4: {label} needs the human's yes — ask in chat, don't silence the check"
    return None


def claude() -> int:
    # A crash would exit 1, which Claude Code doesn't block on: every failure blocks instead.
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            raise ValueError(f"expected a JSON object, got {type(event).__name__}")
        args = event.get("tool_input") or {}
        if not isinstance(args, dict):
            raise ValueError(f"tool_input is a {type(args).__name__}, not an object")
    except Exception as e:  # bad JSON or bytes, nesting past the recursion limit, no stdin at all
        print(f"Keelokit guard: couldn't read the hook input ({type(e).__name__}: {e}), so the call is blocked",
              file=sys.stderr)
        return 2
    try:
        why = tool_problem(event.get("tool_name", ""), args)
    except Exception as e:
        print(f"Keelokit guard: couldn't check this call ({type(e).__name__}: {e}), so it is blocked", file=sys.stderr)
        return 2
    if why:
        print(f"Blocked by Keelokit — {why}", file=sys.stderr)
        return 2
    return 0


def gitleaks(allow: list[dict]) -> int:
    """gitleaks on the staged changes; with active SEC-1 entries, with a config that extends the project's
    own (or the defaults) and allows those paths."""
    cmd = ["gitleaks", "git", "--pre-commit", "--staged", "--redact", "--no-banner"]
    entries = [e for e in allow if e["rule"] == "SEC-1"]
    if not entries:
        return subprocess.run(cmd, cwd=ROOT).returncode
    own = ROOT / ".gitleaks.toml"
    extend = f"path = {toml_str(str(own))}" if own.is_file() else "useDefault = true"
    paths = [gitleaks_path_regex(e) for e in entries]
    config = f"[extend]\n{extend}\n\n[allowlist]\npaths = [{', '.join(toml_str(p) for p in paths)}]\n"
    fd, name = tempfile.mkstemp(suffix=".toml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(config)
        return subprocess.run([*cmd, "--config", name], cwd=ROOT).returncode
    finally:
        os.unlink(name)


def delegated_append() -> bool:
    """True when the staged corrections file is a delegated review's append: HEAD's state.toml delegates (and the
    staged table is the same), the staged file is HEAD's plus rows, and every new row has approver
    `delegated:<run>` with the staged review file of that run showing it approved."""
    head_table = approval_of(head_file(STATE))
    if not delegates(head_table) or approval_of(committed_file(STATE)) != head_table:
        return False
    head, staged = head_file(CORRECTIONS) or b"", committed_file(CORRECTIONS)
    if staged is None or not staged.startswith(head):
        return False
    try:
        old = tomllib.loads(head.decode("utf-8")).get("row", []) if head else []
        rows = tomllib.loads(staged.decode("utf-8")).get("row", [])
    except Exception:
        return False
    if not isinstance(old, list) or not isinstance(rows, list) or rows[:len(old)] != old or len(rows) <= len(old):
        return False
    for row in rows[len(old):]:
        approver = row.get("approver") if isinstance(row, dict) else None
        if not isinstance(approver, str) or not approver.strip().lower().startswith("delegated:"):
            return False
        run = approver.strip()[len("delegated:"):].strip()
        if not RUN_ID.fullmatch(run) or row.get("kind") not in ("backfill", "late"):
            return False
        review = review_data(committed_file(f"{REVIEWS}/{run}.json"), run)
        if not review or review.get("mode") != head_table.get("mode") or not approved_in(row, review["rows"]) \
                or not any(redecided(r, review) for r in review["rows"] if isinstance(r, dict) and
                           (r.get("story"), r.get("commit"), r.get("kind")) ==
                           (row.get("story"), row.get("commit"), row.get("kind"))):
            return False
    return True


def redecided(r: dict, review: dict) -> bool:
    """The recorded facts of a review row (critical, confidence, the verdict models) and the recorded mode and
    human_for still give `approved`, as ledger.py decides."""
    reasons = review.get("human_for")
    reasons = [h for h in ("critical", "disagreement", "low-confidence") if h in reasons] \
        if isinstance(reasons, list) else ["critical", "disagreement", "low-confidence"]
    if review.get("mode") == "mixed" and ((r.get("critical") is not False and "critical" in reasons)
                                         or (r.get("confidence") == "low" and "low-confidence" in reasons)):
        return False
    if review.get("mode") == "delegated" and r.get("critical") is not False and not all(
            isinstance(r.get(k), dict) and "opus" in str(r[k].get("model", "")).lower()
            for k in ("judge_a", "judge_b", "skeptic")):
        return False
    return review.get("mode") in ("delegated", "mixed")


# An alias that puts a config setting before its subcommand (`-c …`, `--config-env …`) hands the hooks
# GIT_CONFIG_PARAMETERS like the person's own `-c` (breaker round 6). A shell alias (`!…`) runs anything: it counts when
# it mentions any of these.
SHELL_ALIAS_SETS_CONFIG = re.compile(r"(?:^|\s)(?:-c|--config-env)(?:\s|=|$)|--config-env|(?i:\binclude(?:if)?\.|allowtamper)")


# git's own options that can set no config nor make git read another repository's or run other programs: ahead of an
# alias's subcommand they leave the yes alone (the coordinator's final review). Any other option counts.
GIT_OPTIONS_NO_CONFIG = {"-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--literal-pathspecs",
                         "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks",
                         "--no-advice", "--no-lazy-fetch"}


def alias_sets_config(value: str) -> bool:
    """An alias's expansion can set config before git parses its subcommand: an option ahead of the subcommand word
    (only git's own come there) other than those that set no config (`--no-pager`, `-p` …): `-c`, `--config-env`,
    `-C dir`, `--git-dir` …; or a shell alias that mentions -c, --config-env, include or allowtamper. `lg = log -c`
    passes -c to log, after its subcommand: no."""
    value = value.strip()
    if value.startswith("!"):
        return bool(SHELL_ALIAS_SETS_CONFIG.search(re.sub(r"[\\'\"]", "", value[1:])))  # -C (a directory) is no -c
    words = git_split(value)
    if words is None:
        return True  # unreadable: count it
    if "allowtamper" in " ".join(words).lower():
        return True
    for word in words:  # git's own options, up to the subcommand
        if not word.startswith("-"):
            return False
        if word not in GIT_OPTIONS_NO_CONFIG:  # -c, --config-env, -C, --git-dir, … or one it doesn't know: counts
            return True
    return False


def git_split(value: str) -> list[str] | None:
    """An alias's words as git splits them (split_cmdline, round 8): blanks separate words outside quotes, quotes join
    pieces, a backslash escapes the next character anywhere but inside single quotes (`"\\-c"` is `-c`). None for an
    unclosed quote, which git refuses too."""
    words, word, quote, i, started = [], "", "", 0, False
    while i < len(value):
        c = value[i]
        if c == "\\" and quote != "'" and i + 1 < len(value):
            word, started, i = word + value[i + 1], True, i + 2
            continue
        if quote:
            if c == quote:
                quote = ""
            else:
                word += c
        elif c in "'\"":
            quote, started = c, True
        elif c.isspace():
            if started:
                words.append(word)
            word, started = "", False
        else:
            word, started = word + c, True
        i += 1
    if quote:
        return None
    return words + [word] if started else words


def allow_tamper_set() -> bool:
    """keelokit.allowTamper as the person gave it (HARN-032): on the commit's command line, `git -c
    keelokit.allowTamper=true commit`, which git hands its hooks as GIT_CONFIG_PARAMETERS. No config file allows, the
    repository's own included: breaker rounds 1, 4 and 5 put allowTamper into a config git reads by files the agent
    writes, and none of them shows as such. The read runs outside any repository, with no system or global config, no
    numbered config environment (GIT_CONFIG_COUNT, which `-c` never sets) and no GIT_CONFIG, so only the command line
    is read; a value from a file the command line includes (`-c include.path=…`) doesn't count. When any alias git can
    see sets config before its subcommand, the command line may be that alias's, not the person's (round 6), and
    nothing allows: fail closed, the person runs `git -c … commit` without such an alias."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE",
                        "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM")
           and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    nowhere = tempfile.mkdtemp()
    try:
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_CEILING_DIRECTORIES=os.path.dirname(nowhere))
        out = subprocess.run(["git", "config", "--show-origin", "--type=bool", "--get-all", "keelokit.allowTamper"],
                             cwd=nowhere, capture_output=True, text=True, env=env)
    finally:
        os.rmdir(nowhere)
    if out.returncode != 0:
        return False
    values = [v for origin, _, v in (line.partition("\t") for line in out.stdout.splitlines())
              if origin == "command line:"]
    if not values or values[-1] != "true" or out.stdout.count("\n") != len(values):
        return False
    voiding = sorted({name for name, value in visible_aliases() if alias_sets_config(value)})
    YES_VOIDED_BY[:] = voiding
    return not voiding


CONFIG_FILE_ENV = ("GIT_CONFIG", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")
YES_VOIDED_BY: list[str] = []  # the aliases that voided the person's yes on this run, to name them


def visible_aliases() -> list[tuple[str, str]]:
    """Every alias value git could have expanded for this commit: read with the hook's environment, again with no
    environment-named config file (round 7: a shell alias ran git with GIT_CONFIG_GLOBAL=/dev/null, hiding the file
    that defines it), and again from the account's own home (one an alias moved HOME or XDG_CONFIG_HOME away from).
    A read that fails gives a value that counts."""
    try:
        import pwd
        home = pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError, OSError):
        home = os.path.expanduser("~")
    plain = {k: v for k, v in os.environ.items() if k not in CONFIG_FILE_ENV}
    standard = {k: v for k, v in plain.items() if k != "XDG_CONFIG_HOME"} | {"HOME": home}
    values = []
    for env in (dict(os.environ), plain, standard):
        out = subprocess.run(["git", *ARGV_PINS, "config", "-z", "--get-regexp", r"^alias\."], cwd=ROOT, capture_output=True,
                             text=True, errors="replace", env=env)
        if out.returncode not in (0, 1):  # 1: no alias at all
            return [("(an alias git could not list)", "-c unreadable")]
        values += [(name, value) for name, _, value in (e.partition("\n") for e in out.stdout.split("\0") if e)]
    return values


# HARN-035: a merge commit is judged by what the merge itself adds. A file a merged parent already on origin/main
# holds byte for byte was judged there; while a merge is in progress it is not the branch's addition. Only whole files:
# no line or match is ever main's on its own (breaker rounds 1 to 3 found three ways to steer that; the coordinator's
# rule). A file both sides changed, or main's edited in the resolution, is judged whole against the first parent:
# take main's version in the merge and re-apply the change in a plain commit. Nothing from the environment or
# config decides what is landed: MERGE_HEAD must hold plain object names, origin/main is the full ref name, and a
# parent counts only when reached from origin/main's tip through commit objects that hash to their names (no replace
# ref, graft, commit-graph or rewritten object makes one). No MERGE_HEAD, no origin/main, a parent not reached: judged
# as before.
OID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# The coordinator's ASCII gate (after breaker rounds 4 to 6, ESC-519, ESC-520, ESC-522): only a path of printable ASCII
# with no backslash or double quote can be main's. Every listing, locale and encoding spells such a path with the same
# bytes, so each lookup sees the same file; any other path is judged as on main, whatever its status.
ASCII_PATH = re.compile(r"[\x20\x21\x23-\x5b\x5d-\x7e]+")


def verified(oids: list[str]) -> dict[str, tuple[str, bytes]]:
    """oid → (kind, body) of each object named that hashes to its name, from one `cat-file --batch`; a missing or
    forged object, or one over MAX_DATA, is left out. Only plain object names are asked for."""
    oids = [o for o in oids if OID.fullmatch(o)]
    algo = plain_git("rev-parse", "--show-object-format").stdout.decode("ascii", "replace").strip() or "sha1"
    if not oids or algo not in ("sha1", "sha256"):
        return {}
    data = plain_git("cat-file", "--batch", stdin="".join(f"{o}\n" for o in oids).encode()).stdout
    found: dict[str, tuple[str, bytes]] = {}
    for oid in oids:
        head, nl, data = data.partition(b"\n")
        fields = head.decode("ascii", "replace").split(" ")
        if not nl or fields[0] != oid:
            break  # the stream is not what was asked for: nothing more from it
        if len(fields) != 3 or not fields[2].isdigit():
            continue  # `<oid> missing`
        size = int(fields[2])
        body, data = data[:size], data[size + 1:]
        if len(body) == size <= MAX_DATA and hashlib.new(algo, f"{fields[1]} {size}\0".encode() + body).hexdigest() == oid:
            found[oid] = (fields[1], body)
    return found


def reached(tip: str, wanted: set[str]) -> tuple[dict[str, str], bool]:
    """Which `wanted` commits `tip` reaches, each with its tree, walking parent by parent through commit objects that
    hash to their names; and whether the walk was whole (no object on the way missing, as in a shallow clone, or
    forged)."""
    # rev-list only says which objects to read at once; the walk below goes by the parents the objects name.
    objects = verified([tip, *plain_git("rev-list", tip).stdout.decode("ascii", "replace").split()])
    found: dict[str, str] = {}
    seen: set[str] = set()
    whole, queue = True, [tip]
    while queue and len(found) < len(wanted):
        objects.update(verified([o for o in queue if o not in objects and o not in seen]))
        parents = []
        for oid in queue:
            if oid in seen:
                continue
            seen.add(oid)
            kind, body = objects.get(oid, ("", b""))
            header = body.split(b"\n\n", 1)[0].decode("ascii", "replace").split("\n")
            if kind != "commit" or not header[0].startswith("tree ") or not OID.fullmatch(header[0][5:]):
                whole = False  # missing (shallow) or forged: no way through it
                continue
            if oid in wanted:
                found[oid] = header[0][5:]
            for line in header[1:]:  # git reads only the run of `parent` lines right after `tree` (ESC-515)
                if not line.startswith("parent "):
                    break
                if OID.fullmatch(line[7:]):
                    parents.append(line[7:])
        queue = parents
    return found, whole


@functools.cache
def landed_parents() -> tuple[tuple[str, str], ...]:
    """(commit, its tree) of each commit a merge in progress brings in (MERGE_HEAD) that is on origin/main and not
    already in HEAD: git reduces a MERGE_HEAD parent HEAD has and writes no merge (breaker round 1, ESC-513). When
    the walk from HEAD can't be read whole, nothing is proved new: none.
    In the pre-merge-commit hook git has written no MERGE_HEAD (HARN-036): the only candidate is origin/main's tip, and
    only when the tree git will commit is exactly git's clean merge of HEAD and that tip."""
    tip, head = (plain_git("rev-parse", "--verify", "-q", f"{ref}^{{commit}}").stdout.decode("ascii", "replace").strip()
                 for ref in ("refs/remotes/origin/main", "HEAD"))
    if MERGE_HOOK and MERGE_HOOK[0]:
        heads = {tip} if OID.fullmatch(tip) and OID.fullmatch(head) and staged_listing().tree and \
            plain_git("merge-tree", "--write-tree", head, tip).stdout.split(b"\n", 1)[0].decode("ascii", "replace") \
            == staged_listing().tree else set()
    else:
        where = plain_git("rev-parse", "--git-path", "MERGE_HEAD").stdout.decode("utf-8", "surrogateescape").strip()
        try:
            heads = set(read_data(ROOT / where).decode("ascii").split()) if where else set()
        except (OSError, GuardLimit, UnicodeDecodeError):
            return ()
    if not heads or not all(OID.fullmatch(h) for h in (*heads, tip, head)):
        return ()
    landed, _ = reached(tip, heads)
    if not landed:
        return ()
    in_head, whole = reached(head, set(landed))
    if not whole and len(in_head) < len(landed):
        return ()
    # git decides the commit's parents on the graph it sees (replace refs, grafts): a parent HEAD has there is reduced,
    # and no merge is written (ESC-517).
    return tuple((c, t) for c, t in landed.items() if c not in in_head and subprocess.run(
        ["git", *ARGV_PINS, "merge-base", "--is-ancestor", c, head], cwd=ROOT, capture_output=True,
        env={**GIT_ENV, "GIT_NO_LAZY_FETCH": "1"}).returncode == 1)


def tree_path(tree: str, path: str) -> tuple[str, str] | None | bytes:
    """(mode, oid) of `path` in `tree`, read through tree objects that hash to their names; None when it has no such
    file, FORGED when an object on the way doesn't hash to its name."""
    entry: tuple[str, str] = ("40000", tree)
    for name in path.split("/"):
        if entry[0] != "40000":
            return None
        obj = verified([entry[1]]).get(entry[1])
        if not obj or obj[0] != "tree":
            return FORGED
        raw, i, width, entry = obj[1], 0, len(entry[1]) // 2, None
        want = name.encode("utf-8", "surrogateescape")
        while i < len(raw):
            space, nul = raw.find(b" ", i), raw.find(b"\0", i)
            if space < 0 or nul < space or nul + 1 + width > len(raw):
                return FORGED
            mode = raw[i:space].decode("ascii", "replace")
            mode = LEGACY_MODES.get(mode, mode)
            if mode not in TREE_MODES:
                return FORGED  # a mode git never writes: the tree is read otherwise by git (breaker round 5)
            if raw[space + 1:nul] == want:
                entry = (mode, raw[nul + 1:nul + 1 + width].hex())
                break
            i = nul + 1 + width
        if entry is None:
            return None
    return entry


# --- HARN-036: the pre-commit judges the tree git commits ---------------------------------------------------------
# git commit writes the index's cached tree (its TREE extension), whatever the entries say, and a sparse index can
# hold a directory where the entries are files; so the guard lists the tree git will write, not its own reading of
# the index. Every name is the bytes git gives (NUL-separated), decoded only as UTF-8 with surrogateescape and
# encoded back the same way, so no locale, quoting or line separator makes one name read as another; every file is
# read by the object id the listing gives it, never by a `:<path>` spelling git may read as an index stage.
EMPTY_BLOBS = {"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
               "473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813"}
MERGE_HOOK: list[bool] = []  # [True] when run as the pre-merge-commit hook (git-pre-merge-commit)
INDEX_DISAGREES = ("the index's entries disagree with the tree git would commit (its cached tree, or a sparse "
                   "entry), so the guard can't tell what this commit holds. Run `git reset` (your files stay) and "
                   "stage again")


# Breaker round 1: a name git's own commands never make, written into the index by hand, is committed as is, and a
# rule that normalizes paths would read it as another file (a registry entry's).
BAD_COMPONENT = ("a path in the index has an empty, `.`, `..` or `.git` component, which git's own commands never "
                 "write: run `git reset` (your files stay) and stage again")
TIP_UNREADABLE = ("refs/remotes/origin/main can't be read as a commit whose objects hash to their names, so what has "
                  "landed (DB-1, the merge exemption) is unknown: fetch origin again")
REPLACED = ("git would read replace refs or grafts for this commit ({what}), so what it builds on can differ from what "
            "the guard reads: remove them (`git replace -d <oid>`, the grafts file, `git config --unset "
            "core.useReplaceRefs`) or commit with GIT_NO_REPLACE_OBJECTS=1 (replace refs only)")
HEAD_UNREADABLE = "HEAD's tree can't be listed (an object is missing or doesn't hash to its name), so nothing is judged"
TREE_UNREADABLE = ("the tree git would commit can't be read whole (an object is missing or doesn't hash to its name, "
                   "one name twice, or a name git never writes; a sparse entry can cause it), so nothing is judged")


class Listing(dict):
    """Each path of the commit that differs from HEAD → its status (A, M, T, D), as text; `.head` and `.new` map each
    path's bytes to its (mode, oid) in HEAD and in the tree git will commit; `.tree` is that tree; `.problem` says why
    the guard can't judge the commit (it is then refused)."""
    head: dict[bytes, tuple[str, str]]
    new: dict[bytes, tuple[str, str]]
    tree: str = ""
    problem: str | None = None


# The only modes git writes (breaker round 5: git reads a mode by its type bits, so another spelling of a directory,
# such as a zero-padded one, read as a file to the guard and as a directory to git).
TREE_MODES = {"40000", "100644", "100755", "120000", "160000"}
# A mode old gits wrote that git still reads as a regular file (breaker round 6: refusing it refused every commit in a
# repository whose history holds one); read as the mode git gives it in the index.
LEGACY_MODES = {"100664": "100644"}


def tree_listing(tree: str) -> dict[bytes, tuple[str, str]] | None:
    """Every file of `tree` (path bytes → (mode, oid)), walked through tree objects that hash to their names, one
    `cat-file --batch` per level (breaker round 3: `ls-tree -r` checks the root tree only, and a subtree rewritten in
    place listed what it pleased). None when an object on the way is missing, forged or no tree, or a tree names one
    entry twice or holds a name git never writes (empty, `.`, `..`, `.git`, a slash)."""
    entries: dict[bytes, tuple[str, str]] = {}
    level = [(b"", tree)]
    while level:
        bodies = hashed_objects({oid for _, oid in level}, "tree")
        below = []
        for prefix, oid in level:
            raw = bodies.get(oid)
            if raw is None:
                return None
            width, at, names = len(oid) // 2, 0, set()
            while at < len(raw):
                space, nul = raw.find(b" ", at), raw.find(b"\0", at)
                if space < 0 or nul < space or nul + 1 + width > len(raw):
                    return None
                mode, name = raw[at:space].decode("ascii", "replace"), raw[space + 1:nul]
                mode = LEGACY_MODES.get(mode, mode)
                child = raw[nul + 1:nul + 1 + width].hex()
                at = nul + 1 + width
                if name in names or name in (b"", b".", b"..") or name.lower() == b".git" or b"/" in name \
                        or mode not in TREE_MODES:
                    return None
                names.add(name)
                if mode == "40000":
                    below.append((prefix + name + b"/", child))
                else:
                    entries[prefix + name] = (mode, child)
        level = below
    return entries


def commit_tree(ref: str) -> str | None:
    """The tree of the commit `ref` names, read from its commit object checked against its name; "" only when the ref
    itself doesn't resolve (an unborn HEAD, no origin/main), None when it resolves to anything that can't be read so
    (breaker round 4, the coordinator's rule: a missing object is never an empty one). The ref is read unpeeled, as
    git reads it, and with no replace ref."""
    oid = plain_git("rev-parse", "--verify", "-q", ref).stdout.decode("ascii", "replace").strip()
    if not oid:
        return None if ref != "HEAD" and ref_exists(ref) else ""
    body = hashed_objects({oid}, "commit").get(oid, b"") if OID.fullmatch(oid) else b""
    tree = body.split(b"\n", 1)[0].decode("ascii", "replace")
    return tree[5:] if tree.startswith("tree ") and OID.fullmatch(tree[5:]) else None


def ref_exists(ref: str) -> bool:
    """Whether `ref` is there in some form though it doesn't resolve (breaker round 5): a loose ref file, broken or a
    dangling symref, or a packed-refs line naming it. Only a ref that isn't there at all is absent."""
    loose = plain_git("rev-parse", "--git-path", ref).stdout.decode("utf-8", "surrogateescape").strip()
    packed = plain_git("rev-parse", "--git-path", "packed-refs").stdout.decode("utf-8", "surrogateescape").strip()
    try:
        lines = (ROOT / packed).read_bytes().split(b"\n") if packed and (ROOT / packed).exists() else []
    except OSError:
        return True
    return bool(loose and os.path.lexists(ROOT / loose)) or any(line.endswith(b" " + ref.encode()) for line in lines)


def head_tree() -> str | None:
    """HEAD's tree (commit_tree): "" for an unborn HEAD only."""
    return commit_tree("HEAD")


def index_listing() -> dict[bytes, tuple[str, str]] | None:
    """Every entry of the index the hook was given (GIT_INDEX_FILE as git set it), expanded from a sparse index;
    None when git can't list it, an entry is unmerged or one path shows twice."""
    out = plain_git("ls-files", "-s", "-z", "--full-name")
    if out.returncode != 0:
        return None
    entries: dict[bytes, tuple[str, str]] = {}
    for record in filter(None, out.stdout.split(b"\0")):
        meta, tab, name = record.partition(b"\t")
        fields = meta.decode("ascii", "replace").split(" ")
        if not tab or len(fields) != 3 or fields[2] != "0" or not OID.fullmatch(fields[1]) or name in entries:
            return None
        entries[name] = (fields[0], fields[1])
    return entries


def written_tree() -> tuple[str, str | None]:
    """(the tree git commits from this index, why there is none): `git write-tree` on a copy of the hook's index, so
    the cached tree counts as it does for git commit and the hook's index is left as it was."""
    index = os.environ.get("GIT_INDEX_FILE") or \
        plain_git("rev-parse", "--git-path", "index").stdout.decode("utf-8", "surrogateescape").strip()
    source = ROOT / index if index else None
    with tempfile.TemporaryDirectory(prefix="keelokit-index-") as tmp:
        copy = Path(tmp) / "index"
        try:
            if source and source.exists():
                shutil.copyfile(source, copy)
        except OSError as e:
            return "", f"the index can't be read ({e})"
        out = subprocess.run(["git", *ARGV_PINS, "write-tree"], cwd=ROOT, capture_output=True,
                             env={**os.environ, "GIT_INDEX_FILE": str(copy)})
    tree = out.stdout.decode("ascii", "replace").strip()
    if out.returncode != 0 or not OID.fullmatch(tree):
        return "", f"git can't write the index's tree ({out.stderr.decode('utf-8', 'replace').strip()})"
    return tree, None


def kind_of(mode: str) -> str:
    return {"120000": "link", "160000": "gitlink"}.get(mode, "file")


@functools.cache
def staged_listing() -> Listing:
    """What this commit changes against HEAD, from the tree git will write (HARN-036): the only listing the rules and
    the merge exemption read (breaker round 5, ESC-520: never a newline-split one). The index entries must be that
    tree's entries exactly, intent-to-add entries aside (empty, never committed), or nothing is judged."""
    listing = Listing()
    listing.head, listing.new = {}, {}
    tree, why = written_tree()
    new = tree_listing(tree) if tree else None
    entries = index_listing() if new is not None else None
    head = head_tree()
    old = None if head is None else tree_listing(head) if head else {}
    if why or new is None or entries is None or old is None:
        listing.problem = why or (HEAD_UNREADABLE if old is None else TREE_UNREADABLE if new is None else
                                  INDEX_DISAGREES)
        return listing
    if any(new.get(p) != e for p, e in entries.items() if not (p not in new and e[1] in EMPTY_BLOBS)) or \
            any(p not in entries for p in new):
        listing.problem = INDEX_DISAGREES
        return listing
    if any(c in (b"", b".", b"..") or c.lower() == b".git" for p in new for c in p.split(b"/")):
        listing.problem = BAD_COMPONENT
        return listing
    listing.head, listing.new, listing.tree = old, new, tree
    for raw in sorted(old.keys() | new.keys()):
        before, after = old.get(raw), new.get(raw)
        if before == after:
            continue
        status = "A" if before is None else "D" if after is None else \
            "T" if kind_of(before[0]) != kind_of(after[0]) else "M"
        listing[raw.decode("utf-8", "surrogateescape")] = status
    return listing


def hashed_objects(oids: set[str], kind: str) -> dict[str, bytes]:
    """oid → body of each object named that is of `kind` and hashes to its name, from one `cat-file --batch` (no size
    bound: a person is at the terminal); a missing, forged or other object is left out, and reads as unreadable."""
    oids = {o for o in oids if OID.fullmatch(o)}
    algo = plain_git("rev-parse", "--show-object-format").stdout.decode("ascii", "replace").strip() or "sha1"
    if not oids or algo not in ("sha1", "sha256"):
        return {}
    order = sorted(oids)
    data = plain_git("cat-file", "--batch", stdin="".join(f"{o}\n" for o in order).encode()).stdout
    found, at = {}, 0
    for oid in order:
        nl = data.find(b"\n", at)
        fields = data[at:nl].decode("ascii", "replace").split(" ") if nl >= 0 else []
        if not fields or fields[0] != oid:
            break  # the stream is not what was asked for: nothing more from it
        if len(fields) != 3 or not fields[2].isdigit():
            at = nl + 1  # `<oid> missing`
            continue
        size = int(fields[2])
        body, at = data[nl + 1:nl + 1 + size], nl + 2 + size
        if fields[1] == kind and len(body) == size and \
                hashlib.new(algo, f"{kind} {size}\0".encode() + body).hexdigest() == oid:
            found[oid] = body
    return found


def blobs(oids: set[str]) -> dict[str, bytes]:
    return hashed_objects(oids, "blob")


def committed_file(path: str, side: str = "new") -> bytes | None:
    """The file at `path` in the tree git commits (or in HEAD's, side "head"); None when it has none, FORGED when it is
    no regular file, its blob doesn't hash to its name or passes MAX_DATA (HARN-003: it proves nothing)."""
    entry = getattr(staged_listing(), side).get(path.encode("utf-8", "surrogateescape"))
    if entry is None:
        return None
    body = blobs({entry[1]}).get(entry[1]) if entry[0] in ("100644", "100755") else None
    return body if body is not None and len(body) <= MAX_DATA else FORGED


def head_file(path: str) -> bytes | None:
    """The file at `path` in HEAD, read as committed_file reads (breaker round 1: no unhashed `HEAD:<path>` read)."""
    return committed_file(path, "head")


def landed_migration(path: str) -> bool:
    """DB-1: a migration under prisma/migrations/ that origin/main's tree has (read through hashed objects; a tree
    that doesn't hash counts as having it)."""
    if "prisma/migrations/" not in path or posixpath.basename(path) == "migration_lock.toml":
        return False
    tip = tip_tree()
    return tip is None or (bool(tip) and tree_path(tip, path) is not None)  # unreadable: landed (fail closed)


# Every diff setting that can change which lines the blob diff marks added, or how it prints them, pinned (config
# from any source reaches the guard's git calls: the coordinator's rule after breaker round 5). Two blobs by id carry
# no path, so no attribute, diff driver or textconv applies; the flags above turn off external diffs, colour and
# renames as well.
DIFF_PINNED = tuple(a for kv in ("diff.noprefix=false", "diff.mnemonicPrefix=false", "diff.algorithm=myers",
                                 "diff.indentHeuristic=true", "diff.suppressBlankEmpty=false", "diff.interHunkContext=0",
                                 "diff.context=0", "diff.relative=false", "diff.external=",
                                 "color.ui=false", "color.diff=false", "core.quotePath=true", "diff.renames=false")
                    for a in ("-c", kv))


def committed_additions(listing: Listing, contents: dict[str, bytes]) -> dict[str, list[str] | None]:
    """Each changed file → its added lines: git's own diff of the two blobs by object id (no path, so no attribute,
    textconv or external diff; read as text, HARN-032), every line of a file that is new or changed kind. No rename
    detection: a file moved out of a QA-4 path adds its patterns where it lands (HARN-003). None for a file whose two
    blobs aren't both read and hashed, or whose diff fails (breaker round 1): it can't be judged.
    `contents` holds HEAD's blobs of changed files too."""
    added: dict[str, list[str] | None] = {}
    for path in listing:
        raw = path.encode("utf-8", "surrogateescape")
        before, after = listing.head.get(raw), listing.new.get(raw)
        if after is None or after[0] == "160000":
            continue
        if before is None or kind_of(before[0]) != kind_of(after[0]):
            if after[1] not in contents:  # breaker round 2: an unreadable new blob is not an empty one
                added[path] = None
                continue
            lines = contents[after[1]].decode("utf-8", "replace").split("\n")
        else:
            run = plain_git(*DIFF_PINNED, "diff", "-U0", "--no-ext-diff", "--no-textconv", "--no-color", "--text",
                            "--no-renames", "--no-relative", f"-O{os.devnull}", before[1], after[1], "--")
            if run.returncode != 0 or before[1] not in contents or after[1] not in contents:
                added[path] = None
                continue
            out = run.stdout.decode("utf-8", "replace").split("\n")
            start = next((i for i, line in enumerate(out) if line.startswith("@@")), len(out))
            lines = [line[1:] for line in out[start:] if line.startswith("+")]
        if any(lines):
            added[path] = lines
    return added


@functools.cache
def tip_tree() -> str | None:
    """origin/main's tip tree, read through its hashed commit object; "" when the ref doesn't resolve (nothing has
    landed), None when it resolves but its commit can't be read so (breaker round 4: never "nothing landed" then)."""
    return commit_tree("refs/remotes/origin/main")


def landed_same(path: str, status: str = "M") -> bool:
    """While a merge is in progress: the staged `path` is exactly as a merged parent on origin/main has it, and as
    origin/main's tip has it, so whatever it holds is main's now. How a listing entry maps to the index and the trees
    (the coordinator's rules after breaker rounds 4 and 5, ESC-519 to ESC-521): only a spelling git's NUL-separated
    listing holds, with that status, and only through the ASCII gate (ASCII_PATH); a change needs an index entry under that very spelling
    equal to the landed parent's entry and the tip's; a deletion (`D`) counts only when HEAD has the path and the
    landed parent, the tip and the index lack it. Absence on both sides alone proves nothing; a copy main has since
    changed (a stale landed side commit, an older main commit) is judged whole."""
    landed = landed_parents()
    tip = tip_tree() if landed else ""
    if not tip or not ASCII_PATH.fullmatch(path) or staged_listing().get(path) != status:
        return False
    staged = staged_listing().new.get(path.encode("utf-8", "surrogateescape"))
    if status != "D":
        return isinstance(staged, tuple) and tree_path(tip, path) == staged and \
            any(tree_path(tree, path) == staged for _, tree in landed)
    head = plain_git("rev-parse", "--verify", "-q", "HEAD^{commit}").stdout.decode("ascii", "replace").strip()
    kind, body = verified([head]).get(head, ("", b""))
    tree = body.split(b"\n", 1)[0].decode("ascii", "replace")[5:] if kind == "commit" else ""
    if staged is not None or not OID.fullmatch(tree) or not isinstance(tree_path(tree, path), tuple) \
            or tree_path(tip, path) is not None:
        return False
    return any(tree_path(t, path) is None for _, t in landed)


# What git gives a pre-commit or pre-merge-commit hook (measured on git 2.43 for commit, -a, paths, --amend, -c, a
# merge, a worktree commit and a resolved merge: the story lists it), and settings that git and the guard read alike.
# Any other GIT_* variable can make git read objects, refs or files the guard doesn't, so it refuses (the coordinator's
# rule after breaker round 5).
GIT_ENV_ALLOWED = {"GIT_INDEX_FILE", "GIT_DIR", "GIT_PREFIX", "GIT_EDITOR", "GIT_REFLOG_ACTION", "GIT_EXEC_PATH",
                   "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE", "GIT_COMMITTER_NAME",
                   "GIT_COMMITTER_EMAIL", "GIT_COMMITTER_DATE", "GIT_NO_REPLACE_OBJECTS", "GIT_CONFIG_PARAMETERS",
                   "GIT_CONFIG_COUNT", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_ASKPASS",
                   "GIT_TERMINAL_PROMPT", "GIT_SSL_CAINFO", "GIT_PAGER",
                   # read by `git config` alone, and how pathspecs are matched: they choose paths, which reach the
                   # index the guard judges (HARN-032 and HARN-003 keep them working)
                   "GIT_CONFIG", "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS",
                   "GIT_ICASE_PATHSPECS",
                   # set by git for a commit from `rebase --exec` (breaker round 6), and transport or merge-message
                   # settings: none changes an object or ref git reads
                   "GIT_CHERRY_PICK_HELP", "GIT_SEQUENCE_EDITOR", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSH_VARIANT",
                   "GIT_MERGE_AUTOEDIT", "GIT_MERGE_VERBOSITY",
                   # the guard runs every call with it too, so git and the guard read alike (breaker round 9)
                   "GIT_NO_LAZY_FETCH"}
GIT_ENV_ALLOWED_RE = re.compile(r"GIT_CONFIG_(?:KEY|VALUE)_\d+")
ENV_REFUSED = ("git runs this commit with {names} set, which can make it read objects, refs or files the guard "
               "doesn't: unset {them} and commit again")


def replaced() -> str | None:
    """Why git, in the environment it runs the commit with, may read objects or refs the guard doesn't, or None:
    a GIT_* variable outside GIT_ENV_ALLOWED, core.useReplaceRefs set anywhere, a replace ref unless
    GIT_NO_REPLACE_OBJECTS is there (any value, as git reads it), a grafts file (breaker rounds 4 and 5)."""
    odd = sorted(k for k in GIT_ENV if k.startswith("GIT_") and k not in GIT_ENV_ALLOWED
                 and not GIT_ENV_ALLOWED_RE.fullmatch(k))
    if odd:
        return ENV_REFUSED.format(names=", ".join(odd), them="it" if len(odd) == 1 else "them")
    found = []
    if plain_git("config", "--get-all", "core.useReplaceRefs").returncode != 1:
        found.append("core.useReplaceRefs is set")
    if "GIT_NO_REPLACE_OBJECTS" not in GIT_ENV:
        out = plain_git("for-each-ref", "--format=%(refname)", "refs/replace/")
        if out.returncode != 0 or out.stdout.strip():
            found.append("replace refs under refs/replace/")
    grafts = plain_git("rev-parse", "--git-path", "info/grafts").stdout.decode("utf-8", "surrogateescape").strip()
    if not grafts or os.path.lexists(ROOT / grafts):
        found.append("a grafts file")
    return REPLACED.format(what=", ".join(found)) if found else None


def git_pre_commit() -> int:
    """The git pre-commit (and, as git-pre-merge-commit, the pre-merge-commit hook): SEC-1, SEC-2, QA-4 and DB-1 on
    the tree git will commit, against HEAD (HARN-036). Nothing missing or unreadable reads as empty: a ref that
    resolves names a commit read through hashed objects, or nothing is judged."""
    problem = replaced()
    listing = staged_listing() if not problem else None
    problem = problem or listing.problem or (TIP_UNREADABLE if tip_tree() is None else None)
    if problem:
        print(f"✖ {problem}", file=sys.stderr)
        return 1
    problems = []
    staged_allow = committed_file(REGISTRY)
    allow = active_allowed(staged_allow)
    allow_tamper = allow_tamper_set()
    for path, status in listing.items():
        found = len(problems)
        # A first commit adding the registry with no active entry (the template's, comments only) lets nothing through;
        # one whose staged blob doesn't hash to its name proves nothing (HARN-003).
        if path == REGISTRY and not allow_tamper and not (status == "A" and not allow and staged_allow is not FORGED):
            problems.append(f"QA-4: {path} is changed. If a human decided this, commit with "
                            "`git -c keelokit.allowTamper=true commit …` and say why in the message.")
        # The template's corrections file (comments only, no [[row]]) may be added; any other change is the human's.
        if path == CORRECTIONS and not allow_tamper and not (status == "A" and not committed_rows()) \
                and not delegated_append():
            problems.append(f"QA-4: {path} (the ledger's approved corrections) is changed. If a person accepted "
                            "these rows, they commit with `git -c keelokit.allowTamper=true commit …`.")
        # A copy that can't be read (over MAX_DATA, no regular file, not hashing to its name) counts as changed, never
        # as "no table" (breaker round 2: an unreadable state.toml read like an absent one).
        if path == STATE and not allow_tamper and (FORGED in (committed_file(STATE), head_file(STATE)) or
                                                   approval_of(committed_file(STATE)) != approval_of(head_file(STATE))):
            problems.append(f"QA-4: the [ledger.approval] table of {STATE} is changed: who approves the ledger's "
                            "corrections is the person's call. If they decided it, they commit with "
                            "`git -c keelokit.allowTamper=true commit …`.")
        if is_env_file(path) and status != "D" and not allowed(allow, "SEC-2", path):
            problems.append(f"SEC-2: {shown(path)} must not be committed")
        if status in ("M", "T", "D") and landed_migration(path):
            problems.append(f"DB-1: {shown(path)} is already on origin/main; add a new migration instead")
        if len(problems) > found and landed_same(path, status):  # HARN-035: main's own change, merged
            del problems[found:]
    # Secrets: the whole committed file, not only its added lines, so one split over two edits or two commits is
    # still whole here. Every blob is read by its object id, at once.
    wanted = {listing.new[p.encode("utf-8", "surrogateescape")][1] for p, st in listing.items() if st != "D"}
    wanted |= {listing.head[p.encode("utf-8", "surrogateescape")][1] for p, st in listing.items() if st == "M"}
    contents = blobs(wanted)
    for path, status in listing.items():
        if status == "D" or allowed(allow, "SEC-1", path):
            continue
        mode, oid = listing.new[path.encode("utf-8", "surrogateescape")]
        if mode == "160000":
            continue  # a submodule's commit holds no text here
        if oid not in contents:
            problems.append(f"SEC-1: {shown(path)} can't be read as git commits it (its object is missing or doesn't "
                            "hash to its name)")
        elif (label := secret_in(contents[oid].decode("utf-8", "replace"))) and not landed_same(path, status):
            problems.append(f"SEC-1: {shown(path)} contains a {label}")
    # A QA-4 entry of the registry (as staged; changing it needs allowTamper) lets the patterns into its file.
    additions = committed_additions(listing, contents)
    problems += [f"QA-4: {shown(f)} can't be compared with HEAD's copy (an object is missing or doesn't hash to its "
                 "name, or git can't diff them)" for f, lines in additions.items() if lines is None]
    tampered = [(f, lbl) for f, lines in additions.items()
                if lines is not None and (lbl := tamper_in("\n".join(lines), f)) and not allowed(allow, "QA-4", f)
                and not landed_same(f, listing.get(f, ""))]
    if tampered and not allow_tamper:
        problems.append(
            f"QA-4: {shown(tampered[0][0])} adds {tampered[0][1]}. If a human decided this, commit with "
            "`git -c keelokit.allowTamper=true commit …` and say why in the message."
        )
    if shutil.which("gitleaks"):
        if gitleaks(allow):
            problems.append("SEC-1: gitleaks found a secret in the staged changes")
    for p in problems:
        print(f"✖ {p}", file=sys.stderr)
    if problems and YES_VOIDED_BY:
        print(f"  keelokit.allowTamper on the command line counts for nothing while {', '.join(YES_VOIDED_BY)} can set "
              "git config before its subcommand (it could have given that yes): remove it and commit again (HARN-032).",
              file=sys.stderr)
    if problems and MERGE_HOOK and MERGE_HOOK[0]:
        print("  `git merge` committing by itself tells the hook nothing of what is merged, so only a clean merge of "
              "origin/main's tip counts main's landed files as main's (HARN-035). git keeps this merge in progress: "
              "`git commit` judges it knowing what it merges (or `git merge --abort`). A merge that needs the person's yes "
              "takes it the same way: `git -c keelokit.allowTamper=true merge …`.", file=sys.stderr)
    return 1 if problems else 0


def shown(path: str) -> str:
    """A path as a message shows it: as is when it is printable, else as Python spells it (no control character or
    stray byte reaches the terminal)."""
    return path if path.isprintable() and path.encode("utf-8", "surrogateescape") == path.encode("utf-8", "replace") \
        else repr(path)[1:-1]


def committed_rows() -> bool:
    """True unless the committed corrections file is TOML with no [[row]] (an unreadable one counts as having rows)."""
    blob = committed_file(CORRECTIONS)
    try:
        return bool(tomllib.loads((blob or b"").decode("utf-8")).get("row")) if blob is not FORGED else True
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return True


GIT_ENV: dict[str, str] = {}  # the environment git itself runs the commit with, replace refs and all
# Settings that make a git call run a program the repository names, or read the work tree: off for every git call of
# the git-hook paths, on its command line (ARGV_PINS).
HOOK_PINS = {"core.fsmonitor": "false", "core.untrackedCache": "false"}


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else ""
    GIT_ENV.update(os.environ)
    # No git call of the guard reads a replace ref: `git replace` would let an agent swap the blob behind
    # `HEAD:<file>` or `:<file>` (the registry it honours) without a commit (HARN-003).
    os.environ.pop("GIT_REPLACE_REF_BASE", None)
    os.environ["GIT_NO_REPLACE_OBJECTS"] = "1"
    if mode == "--claude" and PLUGIN_MODE and (why := git_dir_problem()):  # ESC-280
        print(f"Keelokit guard: {why}; the call is blocked", file=sys.stderr)
        return 2
    if mode == "--claude":
        return claude()
    if mode in ("git-pre-commit", "git-pre-merge-commit"):
        MERGE_HOOK.append(mode == "git-pre-merge-commit")
        # The guard's own git calls run no program the repository names and read config from every source (the
        # coordinator's final breaker, round 8): no fsmonitor or untracked cache (pinned on the command line, after
        # every other source), no lazy fetch through a transport the repository names, and no GIT_CONFIG narrowing
        # what `git config` reads. GIT_ENV keeps the environment git itself commits with, for replaced() to judge.
        os.environ.pop("GIT_CONFIG", None)
        os.environ["GIT_NO_LAZY_FETCH"] = "1"  # a missing object is unreadable, never fetched (breaker round 8)
        ARGV_PINS[:] = [a for key, value in HOOK_PINS.items() for a in ("-c", f"{key}={value}")]
        return git_pre_commit()
    print(f"Keelokit guard: unknown mode {mode or '(none)'} (use --claude or git-pre-commit; git-pre-merge-commit in "
          "that hook)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
