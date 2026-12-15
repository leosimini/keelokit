#!/usr/bin/env python3
"""One guard for two callers, so humans and agents hit the same wall.

    python3 .keelokit/bin/guard.py --claude          Claude Code PreToolUse hook (JSON on stdin)
    python3 .keelokit/bin/guard.py git-pre-commit    git pre-commit hook
    python3 .keelokit/bin/guard.py git-ci BASE HEAD  CI: every commit HEAD brings over BASE (HARN-050)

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

import bisect  # noqa: E402
import datetime as dt  # noqa: E402
import functools  # noqa: E402
import fnmatch  # noqa: E402
import glob as _glob  # noqa: E402
import functools  # noqa: E402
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
    # HARN-050: blanks and newlines around the dot too (`it\n  .skip(`), as JavaScript reads them
    (r"\b(it|test|describe)\s*\.\s*(skip|only|todo)\s*\(", "a skipped or focused test"),
    (r"(?<![\w.])x(it|test|describe)\s*\(", "a disabled test"),
    (r"eslint-disable", "an eslint-disable comment"),
    (r"@ts-(ignore|nocheck)", "a @ts-ignore / @ts-nocheck"),
    # Every spelling of an always-true value (LOG-202): true, True, ${{ true }}, each bare or quoted.
    (r"continue-on-error:\s*(?i:['\"]?(?:true\b|\$\{\{\s*true\s*\}\}))", "continue-on-error in CI"),
]
# git's own options come before the subcommand, and -C, -c and these long ones take the next word
# as their value (`git -C dir commit -n`). A value may be quoted ('' by now) or hold `\ `; it runs to the next blank
# (possessive, HARN-049: only a blank ever followed it, and now a redirection may follow it glued).
GIT_VALUE = r"(?:\\.|[^\s\\])++"
# ESC-279: an option that takes the next word is never also read as a bare `-word` (the look-ahead), so each option
# has one reading and a command that doesn't match fails in linear time (`git -C -C -C …` took minutes).
GIT_TAKES = r"(?:[Cc]|-(?:git-dir|work-tree|namespace|config-env|attr-source))"  # after the option's first dash
# HARN-049: a redirection there is read through too, with its target (`git 2>&1 push`, `git>|f -C d push`): bash
# takes it out of git's words wherever it stands. Each piece is possessive and starts unlike the others, so a line of
# them that names no subcommand still fails in linear time (ESC-279).
GIT_REDIRECT = r"(?:\s++(?:[0-9]++|\{\w+\}|&)?+|&?+)[<>]++[&|]?+\s*+(?:\\.|[^\s\\<>;&|()])*+"
GIT = rf"\bgit(?:\s+(?:-{GIT_TAKES}\s+|-(?!{GIT_TAKES}(?:\s|$))){GIT_VALUE}|{GIT_REDIRECT})*?\s+"
# The rest of that git command: up to a shell separator, or `--`, after which come paths.
# A redirection (`2>&1`, `>>`) is read through, as one token (possessive: one reading), so a flag after it is still
# this command's (ESC-300); HARN-049: the clobber `>|`, `&>` and `&>>` too, whose `|` or `&` is no separator.
# HARN-049 round 4: and a target `--` with it (`git push > -- --force`: the `--` is the file, no end of options)
GIT_ARGS = r"(?:(?!\s--(?![^\s;&|]))(?:&?+[<>]++[&|]?+(?:[ \t]*+--(?![^\s;&|]))?+|[^|;&\n<>]))*"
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
# What a pattern above can't match without: a text that lacks it is not searched, so a line of many `commit` words
# and no `-…n` flag costs no scan per word (HARN-039 round 1; the scan is the same where the flag is there).
GIT_NO_HOOKS_NEEDS = {"QA-2: `commit -n` skips the git hooks": re.compile(r"\s-[aeiopqsvz]*n")}
_GIT_ARGS = re.compile(GIT_ARGS)
# One piece of the run of git's own options and redirections after a `git` (GIT's loop: each piece has one reading).
GIT_PIECE = rf"(?:\s+(?:-{GIT_TAKES}\s+|-(?!{GIT_TAKES}(?:\s|$))){GIT_VALUE}|{GIT_REDIRECT})"


@functools.lru_cache(maxsize=64)
def _git_rule_parts(pattern: str) -> tuple | None:
    """A pattern that starts with GIT: its flags' `git` and option run, the pattern itself, and, where it reads
    GIT_ARGS, the pattern cut there (the git command it names, and the rest)."""
    flags = "(?i)" if pattern.startswith("(?i)") else ""
    if not pattern[len(flags):].startswith(GIT):
        return None
    cut = None
    if GIT_ARGS in pattern:
        head, body = pattern.split(GIT_ARGS, 1)
        cut = (re.compile(head), re.compile(flags + GIT_ARGS + body))
    return re.compile(flags + r"\bgit"), re.compile(flags + GIT_PIECE), re.compile(pattern), cut


def git_rule_search(pattern: str, text: str) -> bool:
    """Whether re.search(pattern, text) finds a match, for a pattern that starts with GIT, in linear time on a long
    segment of many git commands (HARN-049: `git push x git push x …` was quadratic, each git's arguments scanned to
    the segment's end, and widening GIT_ARGS over `>|` made more lines so; round 2: and `git>git>…`, each git's
    options and redirections scanned to the run's end). A `git` whose name ends where a piece of an earlier one's run
    ended, that earlier one having matched nothing, is skipped, and so is one whose name ends inside the arguments of
    such an earlier one: both read the same pieces from there on (each piece has one reading), so every place the rest
    of the pattern could start from it is one it could start from the earlier one. (Round 3: only at a piece's end; a
    `git` glued inside an option's value, `-C dir-git>`, reads pieces of its own from there and is judged.)"""
    parts = _git_rule_parts(pattern)
    if parts is None:
        return re.search(pattern, text) is not None
    gits, piece, whole, cut = parts
    bounds: set[int] = set()  # where a piece of a run that matched nothing ended
    args_end = -1
    for g in gits.finditer(text):
        s = g.start()
        if g.end() in bounds:
            continue
        if cut is None:
            if whole.match(text, s):
                return True
        elif (m := cut[0].match(text, s)) and m.end() > args_end:
            if cut[1].match(text, m.end()):
                return True
            args_end = max(args_end, _GIT_ARGS.match(text, m.end()).end())
        pos = g.end()
        while (p := piece.match(text, pos)) and pos not in bounds:
            bounds.add(pos)
            pos = p.end()
        bounds.add(pos)
    return False


WRITE_CMD = re.compile(r"(>>?|\btee\b|\bcp\b|\binstall\b|\bmv\b|\bsed\s+-i|\bperl\s+-[a-z]*i|\btruncate\b|\brm\b|\btouch\b|\bln\b|\bdd\b)")


def unquoted(cmd: str) -> str:
    """The command with quoted strings emptied, so a commit message or a grep pattern that
    merely mentions `--no-verify` or `fly deploy` doesn't trip the guard. A backslash outside quotes escapes the next
    character (`\\'` starts no quoted string, HARN-032)."""
    return re.sub(r"\\.|'[^']*'|\"(?:\\.|[^\"\\])*\"", lambda m: m[0] if m[0][0] == "\\" else "''", cmd,
                  flags=re.S)


def quoted_ops(segment: str) -> frozenset[str]:
    """HARN-051 R8 fix: the words of the segment that hold a `<` or `>` quoted or escaped, as shlex hands them on
    (`'2>'` and `2\\>` are both `2>`): bash never reads such a word as a redirection, it passes it to the program, with
    the word after it (`git rm -r --ignore-unmatch '2>' '*.json'` removed Claude's settings, its pathspec read as the
    redirection's target). The segment's words as bash splits them at blanks outside quotes, each kept as written."""
    if ("<" not in segment and ">" not in segment) or not any(c in segment for c in "'\"\\"):
        return frozenset()
    words, cur, quote, i, n = [], [], "", 0, len(segment)
    while i < n:
        c = segment[i]
        if quote:
            if c == "\\" and quote == '"' and i + 1 < n:
                cur.append(segment[i:i + 2])
                i += 2
                continue
            quote = "" if c == quote else quote
        elif c in " \t\r\n":
            if cur:
                words.append("".join(cur))
            cur, i = [], i + 1
            continue
        elif c == "\\" and i + 1 < n:
            cur.append(segment[i:i + 2])
            i += 2
            continue
        elif c in "'\"":
            quote = c
        cur.append(c)
        i += 1
    if cur:
        words.append("".join(cur))
    out: set[str] = set()
    for w in words:
        if ("<" in w or ">" in w) and any(c in w for c in "'\"\\"):
            try:
                out.update(shlex.split(w, posix=True))
            except ValueError:
                out.add(w)
    return frozenset(out)


def is_env_file(path: str) -> bool:
    # HARN-050: case-folded, as a case-insensitive file system (macOS, Windows) reads `.ENV`; the exemptions stay as
    # spelled (breaker round 1: folding them too let `.env.EXAMPLE` and `.env.CI` through, which the hook refused)
    name = Path(path).name
    if name in ENV_OK or name.endswith(".example"):
        return False
    name = name.casefold()  # casefold, not lower: `ſ` is `s` to a case-insensitive file system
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
SHELLS = {"sh", "bash", "rbash", "zsh", "dash", "ksh"}
CORRECTIONS_WHY = (f"QA-4: {CORRECTIONS} holds the ledger's approved corrections and is the human's: propose rows "
                   "with `ledger.py backfill --propose` or `ledger.py correct`; a person accepts them in their terminal")
ACCEPT_WHY = ("QA-4: `ledger.py backfill --accept` approves ledger corrections and is a person's, in their own "
              "terminal: propose the rows and ask in chat")


_CALL_MEMO: list[dict | None] = [None]  # (HARN-048 speed: alive only inside one top-level bash_problem call)


def per_call(fn):
    """HARN-048 speed: keep fn's answers for the rest of the top-level bash_problem call (the split readings repeat the
    words of the others); outside such a call, fn runs as it is. Only for functions of their arguments, the files
    and the environment, which no part of one call changes."""
    @functools.wraps(fn)
    def kept(*args):
        memo = _CALL_MEMO[0]
        if memo is None:
            return fn(*args)
        key = (fn.__name__, args)
        if key not in memo:
            memo[key] = fn(*args)
        return memo[key]
    return kept


@per_call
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


_SEGMENTS: dict[str, list[str]] = {}  # a line is split once (a long one is split by several checks)


def segments(cmd: str) -> list[str]:
    """The command split at `&&`, `||`, `;`, `|` and newlines that are outside quotes."""
    if (hit := _SEGMENTS.get(cmd)) is not None:
        return list(hit)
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
    if len(_SEGMENTS) > 4096:
        _SEGMENTS.clear()
    _SEGMENTS[cmd] = [*out, cur]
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


# `~+`, `~0`, `~+N`, `~-N`, `~N`: the directory stack, read as the current directory, toward refusing (HARN-034)
PWD_FORMS = re.compile(r"^(?:\$PWD|\$\{PWD\}|\$\(pwd\)|`pwd`|~(?:[+-]\d*|\d+))(?=/|$)")
HOME_FORMS = re.compile(r"^(?:~[A-Za-z_][\w.-]*|~|\$HOME|\$\{HOME\})(?=/|$)")  # `~user`: a home, toward refusing (HARN-034)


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


@per_call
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


@functools.lru_cache(maxsize=64)  # (HARN-047 R4 speed: each reading's documents repeat the same texts)
def harness_removal(cmd: str, comments: bool = False, top: bool = False) -> bool:
    """ESC-282, best effort like every shell rule: a command that deletes or moves .keelokit/ or .keelokit/bin/ whole
    (rm, rmdir, git rm, mv as a source, find … -delete/-exec). HARN-047: each segment read as main read it, and also
    past what may come before the command (harness_command_words). top (HARN-051 R5 narrowing, part of the cache key):
    cmd is the hook's own command, not a script, eval string or substitution it runs, so a find alone may be spared."""
    memo: dict[str, str | None] = {}  # (R7 speed: each word's protected_tree once per call, the alts repeat them)
    line = top and find_alone(cmd)  # (HARN-051 R5: a find is spared only as the whole command)
    for segment in segments(cmd):
        # (R7: and with each `#` that starts no comment, quoted, escaped or inside a word, read as a plain character:
        # shlex leaves no quotes, and `( rm -rf "#old" .keelokit )` deletes the harness past the comment cut)
        for text in ([segment, plain_hashes(segment)] if "#" in segment else [segment]):
            if text is not segment and text == segment:
                continue
            try:
                words = shlex.split(text, posix=True)
            except ValueError:
                words = text.split()
            if comments:  # (round 2: a word that starts a comment, and every word after it, dropped)
                words = words[:next((k for k, w in enumerate(words) if w.startswith("#")), len(words))]
            main = list(words)
            while main and (main[0] in PREFIXES or ("=" in main[0] and not main[0].startswith("-"))):
                main = main[1:]
            alts: list[list[str]] = []
            if harness_words(main, memo=memo, spare=line) or \
                    harness_words(harness_command_words(words, alts=alts), True, memo, line):
                return True
            # (R6: and each word the head reading dropped on what follows it, `x )`, `f ()`, `f ( )`, read as the
            # command there, as before R5: shlex leaves no quotes, and `( rm ")" -rf .keelokit )` deletes the harness)
            if any(harness_words(command_tail(alt), True, memo, line) for alt in alts):
                return True
    return False


def plain_hashes(segment: str) -> str:
    """The segment with each `#` that starts no comment (quoted, escaped, or not at a word's start) as `\x01`."""
    out, quote, i, start = [], "", 0, True
    while i < len(segment):
        c = segment[i]
        if c == "\\" and quote != "'" and i + 1 < len(segment):
            out.append(c + ("\x01" if segment[i + 1] == "#" else segment[i + 1]))
            i, start = i + 2, False
            continue
        if quote:
            quote = "" if c == quote else quote
            out.append("\x01" if c == "#" else c)
        elif c in "'\"":
            quote = c
            out.append(c)
        elif c == "#" and not start:
            out.append("\x01")
        else:
            out.append(c)
        start = not quote and c in " \t\n;&|()<>"  # (an operator ends a word: `(x)# …` is a comment)
        i += 1
    return "".join(out)


HEAD_SKIP = PREFIXES | {"{", "}", "(", ")", "then", "do", "else", "elif", "if", "while", "until", "!", "time",
                        "builtin", "command", "eval", "exec", "&", "coproc", "-p", "--"}  # LEADING's words and more
CASE_PATTERN = re.compile(r"\(?[^()]*\)")  # `x)`, `(x)`, `*)`, `a|x)`, (R4) `"a b")`
# (R6: a function's name is any word bash takes for one, `:()`, `a:b()`, `@x()`, `a/b()`, not only `[\w.-]+`)
FN_NAME = r"[^\s()<>;&|'\"\\$`={}#!][^\s()<>;&|'\"\\$`={}]*"
FUNCTION_HEAD = re.compile(FN_NAME + r"\(\)\{?")  # `f()`, `f(){`


def harness_command_words(words: list[str], keep_eval: bool = False, alts: list[list[str]] | None = None) -> list[str]:
    """HARN-047 rounds 1 and 2: the words from the command a segment runs, past a group's or subshell's opener (glued
    too, `(rm`, `!(rm`), reserved words, `!`, `time -p`, `exec`, a case pattern, a function head (`f()`, `f ()`,
    `f(){`, `function f`), the `&` a `|&` leaves, prefixes and assignments: `{ rm …; }`, `if …; then rm …`, `x) rm …;;`
    run the command too. Words from the first that starts a comment on are dropped."""
    words = list(words)
    for _ in range(64):
        if not words:
            break
        w = words[0]
        if keep_eval and w == "eval":  # (round 3: for shell_scripts, which reads eval's words as its script)
            break
        if w == "function":
            # (R5: and a subshell glued to the name, `function f(rm …)`, `function f()(rm …)`: the name only)
            rest = re.sub(r"^[^(){}\s]+", "", words[1]) if len(words) > 1 else ""
            words = ([rest] if rest else []) + words[2:]
        elif w == "coproc" and len(words) > 2 and words[2][:1] in "{(":  # `coproc x { rm …; }`: the word and the name
            if alts is not None:
                alts.append(words[1:])  # (R6: `coproc rm "()" …` too: the name read as the command there as well)
            words = words[2:]
        elif w == "coproc" and len(words) > 1 and (m := re.match(FN_NAME + r"(?=[({])", words[1])):  # (R5: `coproc x(rm`)
            words = [words[1][m.end():]] + words[2:]
        elif w == "case" and "in" in words[2:4]:  # `case x in x) rm …`: the word and `in`, then the pattern
            words = words[words.index("in", 2) + 1:]
            # (round 3: the pattern up to its `)`, spaced `x )` or glued to the command `x)rm`)
            close = next((k for k, x in enumerate(words) if ")" in x), None)
            if close is not None and close < 4:
                rest = words[close].split(")", 1)[1]
                words = ([rest] if rest else []) + words[close + 1:]
        elif w == "exec" and len(words) > 1 and words[1] in ("-a", "-c", "-l", "-cl", "-lc"):  # (round 3: its options)
            words = ["exec"] + words[(3 if words[1] == "-a" else 2):]
        elif m := re.fullmatch(r"(?:[0-9]*|\{\w+\}|&)(?:[<>]+[&|]?)(\S*)", w):  # (round 3: a leading redirection)
            # (R4: its target glued only when a word follows the operator: `>> log rm …`, `>& log`, `<<< x` are spaced)
            words = words[1:] if m.group(1) else words[2:]
        elif len(words) > 1 and words[1].startswith("()") and re.fullmatch(FN_NAME, w):
            if alts is not None:
                alts.append(list(words))  # (R6: `rm "()x" …` too: the word read as the command there as well)
            words = ([words[1][2:]] if words[1][2:] else []) + words[2:]  # (R5: and `f ()(rm …)`)
        elif len(words) > 2 and words[1] == "(" and words[2].startswith(")") and re.fullmatch(FN_NAME, w):
            if alts is not None:
                alts.append(list(words))
            words = ([words[2][1:]] if words[2][1:] else []) + words[3:]  # (R5: `f ( ) { rm …; }`)
        elif w in HEAD_SKIP or FUNCTION_HEAD.fullmatch(w) or ("=" in w and not w.startswith("-")) or \
                (CASE_PATTERN.fullmatch(w) and len(words) > 1):
            words = words[1:]
        elif len(words) > 1 and words[1].startswith(")") and \
                re.fullmatch(r"[^(){}!`]+|" + FN_NAME + r"\(", w):  # (not a substitution's word, `$(cat) )`)
            # (R5: a word before a spaced close, a case pattern `x | y ) rm …` or a function head `f( ) { rm …; }`;
            # R6: and a close glued to the command, a later arm's `b|a )rm …`, which segments split at its `|`)
            if alts is not None:
                alts.append(list(words))
            words = ([words[1][1:]] if words[1][1:] else []) + words[2:]
        elif m := re.match(r"(?:if|then|else|elif|do|while|until|time|coproc|-p|--|" + FN_NAME + r"\(\)\{?)(?=\()", w):
            words = [w[m.end():]] + words[1:]  # (R4: a reserved word or function head glued to a subshell, `then(rm …)`)
        elif w.startswith("()") and len(w) > 2:  # (R5: what `function f()(rm …)` leaves, `()(rm …)`)
            words = [w[2:]] + words[1:]
        elif (m := re.match(r"\(?[^()]*\)", w)) and m.end() < len(w):
            words = [w[m.end():]] + words[1:]  # (R5: a later case arm's pattern glued to its command, `x)rm`, `x)(rm`)
        elif w.startswith("&") and len(w) > 1:  # (R5: `|&(rm …)`; R6: and `|&rm …`, a redirection `&>` read above)
            words = [w[1:]] + words[1:]
        elif w[:1] in "({!" and len(w) > 1:
            rest = w.lstrip("(!")  # (R6: a brace that names a descriptor stays, `({fd}>f rm …)`)
            words = [rest if re.match(r"\{\w+\}[<>]", rest) else w.lstrip("({!")] + words[1:]
            if not words[0]:
                words = words[1:]
        else:
            break
    return command_tail(words)


def command_tail(words: list[str]) -> list[str]:
    """harness_command_words' end: words from the first that starts a comment on dropped, and trailing closes."""
    cut = next((k for k, w in enumerate(words) if w.startswith("#")), len(words))
    words = words[:cut]
    while words and re.fullmatch(r"[)}&;|]+", words[-1]):  # (round 2: `( mv a/b /tmp/ )`: the close is no target)
        words = words[:-1]
    return words


GLUED_END = re.compile(r"[)}&|;<>]")
FIND_ACTIONS = ("-delete", "-exec", "-execdir", "-ok", "-okdir")  # a find's actions that may remove


def harness_words(words: list[str], glued: bool = False, memo: dict[str, str | None] | None = None,
                  spare: bool = False) -> bool:
    """harness_removal for one segment's words, the command first. With `glued` (HARN-047), a target is also read cut
    at a close, `&`, `|`, `;` or a redirection glued to it (`(rm -rf .keelokit)`, `rm -rf .keelokit&`), never empty."""
    if not words:
        return False
    name = Path(words[0]).name
    if name == "git" and any(w in ("switch", "checkout") for w in words) and \
            any(w == "--orphan" or w.startswith("--orphan=") for w in words):
        return True  # an orphan branch empties the tree and HEAD of .keelokit at once (ESC-290)
    if name == "git" and "mv" in words:
        args = mv_sources(words[words.index("mv") + 1:])
    elif name == "git" and "rm" in words:
        args = words[words.index("rm") + 1:]
        args += [x for w in args if (x := pathspec_from_top(w)) is not None]  # (HARN-051 R2: `:/`, `:(top)`, `:!x`)
    elif name in ("rm", "rmdir", "unlink", "shred", "trash"):
        args = words[1:]
    elif name == "mv":
        args = mv_sources(words[1:])
    # (HARN-051 R1 fix: and `-okdir`, which runs its program like `-execdir` once stdin answers `y`: `find . -name
    # bin -okdir rm -rf {} \; <<< y` removed .keelokit/bin unseen, on main too)
    elif name == "find" and any(w in FIND_ACTIONS or glued and GLUED_END.split(w, 1)[0] in FIND_ACTIONS
                                for w in words):
        # HARN-051: a find that can't take .keelokit or its bin in (find_spared) judges only its programs' words, when
        # it is the hook's whole command (spare, R5 narrowing); else, and with no starting point, find's own `.` too
        # (`find -delete` removed the harness unseen on main)
        spared = find_spared(words) if spare else None
        if spared is None:
            built = find_program_targets(words)
            if built is None:
                return True
        args = words[1:] + ["."] * (not find_starts(words)) + built if spared is None else spared
    else:
        return False
    tree = protected_tree if memo is None else (lambda x: memo[x] if x in memo else memo.setdefault(x, protected_tree(x)))
    for w in args:
        if w.startswith("-"):
            continue
        if tree(w):
            return True
        if glued and (m := GLUED_END.search(w)) and m.start() and tree(w[:m.start()]):
            return True
    return False


FIND_PLAIN_PATH = re.compile(r"[\w.,:@%+=/~{}-]+")  # (R7: a word read as one path, no script or option around it)
FIND_CLIMB_MAX = 16  # (R7: the most `..` a word under -exec or -execdir is read at each depth for; past it, to the rule)
FIND_READS_MAX = 1024  # (R7: the most distinct paths a find's programs are read to reach; past it, to the rule: junk)


def find_program_targets(words: list[str]) -> list[str] | None:
    """HARN-051 R6 fix, for a find read as main reads it: the paths its programs reach past their words as written.
    -exec/-ok put the match where `{}` sits glued, a path that starts with a starting point: each word holding one is
    also read with each start there, and the text before it alone (`find /bin -maxdepth 0 -exec rm -rf .keelokit{} \\;`
    removed .keelokit/bin, on main too). -execdir/-okdir run in the match's own directory, which the guard can't place:
    None (left to the rule as a refusal) for a word there that holds the match glued, but a plain suffix (`{}.bak`, read
    with each start's name), or that climbs out with `..` (`-execdir rm -rf ../../<project> \\;` from a match in src); and
    for a built path naming Claude's directory, the hooks or git's."""
    starts = list(dict.fromkeys(find_starts(words))) or ["."]
    out: list[str] = []
    beside: list[str] = []  # (R7: what -execdir's words reach, judged by what they name, as main judges a word)
    i, n = find_starts(words, True), len(words)
    writes = "-delete" in words
    while i < n:
        w = words[i]
        if w not in FIND_RUNS:
            i += 1
            continue
        end = next((k for k in range(i + 1, n) if words[k] == ";" or (words[k] == "+" and words[k - 1] == "{}")), n)
        group = words[i + 1:end]
        writes = writes or find_writes_match(group)
        # (R7 fix: git run by the find, its pathspec magic read from the top as harness_words reads `git rm`'s:
        # `find src -maxdepth 0 -exec git rm -rq ':(top).keelokit' \;` removed the harness, on main too)
        if any(Path(x).name == "git" for x in group):
            out += [x for a in group if (x := pathspec_from_top(a)) is not None]
        for k, a in enumerate(group):
            if a == "{}" or (k == 0 and w in ("-execdir", "-okdir")):
                continue  # (the match itself is judged as the start below; the program's own name writes nothing)
            glued = "{}" in a
            climb = len(re.findall(r"(?:^|[/=\s'\"])\.\.(?=$|[/\s'\";)])", a.split("{}", 1)[-1]))
            if climb > FIND_CLIMB_MAX:
                return None  # (a long climb is no everyday word: each depth read would cost the line's length again)
            if w in ("-execdir", "-okdir"):
                # (R7 fix: the match's directory is its start's parent for the start itself and a directory at some
                # depth below the start for the rest: each depth up to the word's climb is read, an unknown name
                # standing for each directory between, `_`, instead of R6's refusal of any `..` or `{}/…`, which
                # refused `-execdir mv {} ../archive/ \;` main allowed. A relative word ran beside the start too:
                # `find /bin -maxdepth 0 -execdir rm -rf <the root without its leading /> \;` ran in `/` and removed
                # the project, on main too)
                if glued and (not a.startswith("{}") or a.count("{}") > 1) or climb and (a.startswith("-") or not
                                                                                        FIND_PLAIN_PATH.fullmatch(a)):
                    return None  # (a climb in an option or a script, `sh -c 'rm -rf ../../x'`: as R6, to the rule)
                for s in starts:
                    e = posixpath.normpath(expand_word(s))
                    if glued:  # (`{}` is `./<the match's name>`, in its directory: the start itself at depth 0)
                        beside += [e + "/_" * d + a[2:] for d in range(climb + 2)]
                    elif not a.startswith("-"):
                        # (a script's words too: `-execdir sh -c 'truncate -s0 settings.json' \;` from .claude)
                        parts = [a] if FIND_PLAIN_PATH.fullmatch(a) else re.split(r"[\s'\";|&()<>`$]+", a)
                        for t in parts:
                            if t and not t.startswith("-") and not posixpath.isabs(expand_word(t)):
                                beside += [posixpath.join(posixpath.dirname(e), t)] + \
                                    [posixpath.join(e + "/_" * d, t) for d in range(climb + 1)]
            elif glued:
                before, after = a.split("{}", 1)
                # (R7 fix: the match sits at some depth below its start, so a `..` past the `{}` climbs from there:
                # each depth up to the climb is read, `_` standing for each directory between: `find src -mindepth 1
                # -type d -exec rm -rf {}/../../../<project> \;` removed the project and `{}/../../.claude` the
                # settings, on main too. Two matches in one word with a climb: left to the rule. The text before the
                # match alone with each start, R6's, when there is any: the start alone is judged as a start below)
                if climb and ("{}" in after or not FIND_PLAIN_PATH.fullmatch(a)):
                    return None
                for s in starts:
                    out += [before + s + "/_" * m + after for m in range(climb + 2)] + ([before + s] if before else [])
        i = end + 1
    # (R7 fix: and a find that may write started at Claude's settings, the hooks while they are on, or git's own hooks
    # or config: `find .claude -delete`, `find .githooks -type f -exec chmod -x {} +`, `find .git -name config -exec
    # cp x {} \;`, on main too. Claude's directory or git's whole only with a -name that keeps clear of the settings,
    # or of git's config and hooks, `find .git -name '*.lock' -delete`, and no operator that could join another branch)
    for s in starts if writes else []:
        rel = harness_rel(s).rstrip("/") or "/"
        if claude_dir(rel):
            if not find_named_clear(words, SETTINGS_NAMES):
                return None
        elif rel == ".git" or rel.startswith(".git/worktrees"):
            if not find_named_clear(words, GIT_NAMES):
                return None
        elif find_reaches_protected(rel):
            return None
    reads = list(dict.fromkeys(out + beside))
    if len(reads) > FIND_READS_MAX or any(find_reaches_protected(x) for x in reads):
        return None
    # (and one that builds Claude's directory, the hooks or git's, `.claud{}` from a start `e`, as find_spared reads them)
    if any(harness_rel(x).split("/")[0] in (".githooks", ".claude", ".git") for x in out):
        return None
    return reads


def find_writes_match(group: list[str]) -> bool:
    """HARN-051 R7 fix: whether the program a find runs (its words to `;` or `+`) may write the match itself: anything
    but a reader (FIND_READERS) handed `{}` whole, but cp handed it only as a source (`cp {} ../backup/`). A word with
    `{}` glued is judged as the path it builds (find_program_targets); a program without `{}` may write where -execdir
    runs it (`-execdir sh -c 'rm -f *' \\;`)."""
    if not group:
        return True
    name = Path(group[0]).name
    if name in FIND_READERS and "/" not in group[0]:
        return False
    if name == "cp" and "{}" in group and (group[0] == "cp" or group[0].startswith(STD_BINS)):
        plain = [w for w in group[1:] if not w.startswith("-")]
        target = any(w in ("-t", "--target-directory") or w.startswith("--target-directory=") or
                     re.fullmatch(r"-[a-zA-Z]*t[a-zA-Z]*", w) for w in group[1:])
        return not target and bool(plain) and plain[-1] == "{}"
    return True


def find_reaches_protected(word: str) -> bool:
    """HARN-051 R7 fix: a path a find's program may write through, read from the root (`src/../../<project>/.claude` is
    the root's own): Claude's settings or directory, the hooks while they are on, git's config or hooks."""
    w = expand_word(word)
    rel = harness_rel(w if posixpath.isabs(w) else posixpath.join(str(ROOT), w))
    return claude_settings(rel) or claude_dir(rel) or hooked(rel) or git_internal(rel) or rel.startswith(".git/hooks/")


# HARN-051 R7 fix: the names a find started in git's directory may not match to write there (find_named_clear)
GIT_NAMES = {"config", "config.worktree", "hooks", "worktrees", "pre-commit", "pre-push", "commit-msg",
             "prepare-commit-msg", "pre-merge-commit", "pre-rebase", "post-checkout", "post-merge", "pre-applypatch",
             "applypatch-msg", "pre-auto-gc", "post-rewrite", "reference-transaction"}


def find_named_clear(words: list[str], names: set[str]) -> bool:
    """HARN-051 R7 fix: a find started in a directory that holds a protected file keeps clear of it: a `-name`/`-iname`
    before its first action that matches none of names, in an AND chain (a negated primary narrows it, as find_spared
    reads one; an operator that could join another branch leaves the find to the rule)."""
    k, n = find_starts(words, True), len(words)
    while k < n:
        w = words[k]
        if w in ("-o", "-or", ",", "(", ")") or w in FIND_ACTIONS:
            return False
        if w in ("!", "-not"):
            k += 3 if k + 1 < n and (words[k + 1] in FIND_TAKES) else 2
            continue
        if w in ("-name", "-iname") and k + 1 < n:
            fold = (lambda x: x.lower()) if w == "-iname" else (lambda x: x)
            if not re.search(r"[$`\\{]", words[k + 1]) and not name_may_match(words[k + 1], names, fold):
                return True
            k += 2
            continue
        k += 2 if w in FIND_TAKES else 1
    return False


def pathspec_from_top(word: str) -> str | None:
    """HARN-051 R2 fix: what a pathspec with git's magic names, as a path from the top of the work tree: `:/x` and
    `:(top)x` name x from the root (`git rm -rf :/` removed the whole tree, .keelokit with it, on main too), and an
    exclusion (`:!x`, `:^x`, `:(exclude)x`) or any other magic names everything else, read as the root. None: no magic."""
    # (R3 fix: the short form as git reads it, magic characters then an optional `:`: `:/:.keelokit` and `::x` name
    # x, `:/!src` excludes src from the top, everything else; the long form's glob, icase and literal name their
    # pattern, icase in lower case, so `:(glob)**/*.pyc` is no longer the whole tree)
    if not word.startswith(":") or len(word) < 2:
        return None
    if word.startswith(":("):
        if ")" not in word:
            return "."
        magic, rest = word[2:].split(")", 1)
        kinds = {m.strip().split(":", 1)[0] for m in magic.split(",")}
        if not kinds <= {"top", "literal", "glob", "icase"}:
            return "."
        return (rest.lower() if "icase" in kinds else rest) or "."
    m = re.match(r":([/!^]*):?", word)
    return "." if set(m.group(1)) & {"!", "^"} else (word[m.end():] or ".")


# HARN-051: what find reads after its starting points, for find_spared. A primary of this table and its value, an
# action, `-a` and `-and`: anything else (an operator that can join another branch, `-o`, `!`, `(`, `,`; a primary that
# writes, `-fprint`; a word glued to a separator) leaves the command to the rule as main read it.
FIND_TAKES = {"-name", "-iname", "-type", "-xtype", "-maxdepth", "-mindepth", "-mtime", "-mmin", "-atime", "-amin",
              "-ctime", "-cmin", "-size", "-newer", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex",
              "-regextype", "-user", "-group", "-uid", "-gid", "-perm", "-links", "-inum", "-samefile", "-used",
              "-newermt", "-newerct", "-newerat", "-fstype", "-lname", "-ilname"}
FIND_FLAGS = {"-a", "-and", "-prune", "-depth", "-d", "-empty", "-xdev", "-mount", "-print", "-print0", "-ls",
              "-nouser", "-nogroup", "-readable", "-writable", "-executable", "-follow", "-noleaf", "-daystart",
              "-true", "-ignore_readdir_race", "-noignore_readdir_race", "-quit"}
FIND_RUNS = {"-exec", "-execdir", "-ok", "-okdir"}
# Programs that read the files find hands them and remove nothing: a find that runs only these removes nothing.
FIND_READERS = {"grep", "egrep", "fgrep", "rg", "cat", "head", "tail", "wc", "ls", "file", "stat", "du", "md5sum",
                "sha1sum", "sha256sum", "sha512sum", "shasum", "basename", "dirname", "realpath", "readlink", "echo",
                "printf", "diff", "cmp"}
# HARN-051 R2 fix: the programs a find may run on what it matched when it isn't a reader: each touches only the words
# it is given (`{}`, judged by the -name filter, and its other words, judged as targets). Any other program (a shell,
# an interpreter, env, sudo, xargs, `{}` itself, a script) may reach anything from the path it is handed
# (`sh -c 'rm -rf "$1"/../bin' _ {}`): the find is left to the rule.
FIND_WRITERS = {"rm", "rmdir", "unlink", "shred", "mv", "cp", "chmod", "chown", "chgrp", "touch", "truncate", "sed",
                "gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz", "zstd", "dos2unix", "unix2dos"}
STD_BINS = ("/bin/", "/usr/bin/", "/usr/local/bin/")  # a program named by its path: only from these
FIND_SED = re.compile(r"s([^\w\s\\])(?:(?!\1)[^\\\n]|\\.)*\1(?:(?!\1)[^\\\n]|\\.)*\1[gIi0-9]*")
FIND_SED_OPTS = re.compile(r"-[Enrsuz]+|-i\S*|--in-place(?:=\S*)?|--regexp-extended|--quiet|--silent|-e")


# HARN-051 R5 narrowing: the one command a find with an action is spared as (find_spared), the hook's whole command:
# `find` first, then letters, digits, blanks and `_ . / , : = + % @ - * ?`, the find words `{}`, `\;`, `\(`, `\)` and
# `!` standing alone, single-quoted text with no newline, and double-quoted text with no `$`, backquote, backslash, `!`
# or newline; nothing that moves the shell, sets a variable, pipes, redirects (but up to two FIND_ALONE_TAIL, none of
# which writes a file), substitutes or runs a script around it. The one `$` read: `$PWD` as the first start
# (FIND_ALONE_PWD), which find_spared reads as the root; a simple line assigns nothing, so PWD is the shell's own. Round 1
# to 4 read the find's line around it instead, and each round found more of the line's ways to move the shell, use what
# the find prints or change what a program name runs.
FIND_ALONE = re.compile(r"""find(?=[ \t])(?:[ \t](?:\{\}|\\;|\\\(|\\\)|!)(?=[ \t]|\Z)|'[^'\n]*'|"[^"$`\\!\n]*"|"""
                        r"[A-Za-z0-9 \t_.,/:=+%@*?-])*")
FIND_ALONE_TAIL = re.compile(r"(?: (?:2>/dev/null|1?>/dev/null|2>&1|&>/dev/null)){1,2}\Z")
FIND_ALONE_PWD = re.compile(r"""find[ \t]+("\$PWD"|"\$\{PWD\}"|\$PWD|\$\{PWD\})(?=[ \t]|\Z)""")
FIND_ALONE_PIECE = re.compile(r"""'([^'\n]*)'|"([^"\n]*)"|([ \t]+)|(\\.|[^'" \t])""", re.S)


def find_alone(cmd: str) -> bool:
    """HARN-051 R5 narrowing: the command is one simple find (FIND_ALONE), its first start maybe `$PWD`
    (FIND_ALONE_PWD; unquoted only where the root's path holds no blank or glob character), ending in at most two
    FIND_ALONE_TAIL redirections."""
    text = FIND_ALONE_TAIL.sub("", cmd, count=1)
    if m := FIND_ALONE_PWD.match(text):
        if not m.group(1).startswith('"') and re.search(r"[ \t\n*?\[]", str(ROOT)):
            return False
        text = text[:m.start(1)] + "." + text[m.end(1):]
    return bool(FIND_ALONE.fullmatch(text)) and find_alone_literal(text)


def find_alone_literal(text: str) -> bool:
    """HARN-051 R6 fix: each word of a find alone holding an unquoted `*` or `?` matches nothing in the root, so bash
    hands it to find as written (a fresh shell has no nullglob or failglob); one with a `/` is never read. A glob bash
    expands is no word the guard read: `find . -name ?? -exec rm -rf {} +` ran `-name 'b*'` once a file named `b*` sat
    in the root, and removed .keelokit/bin."""
    words, cur, globbed = [], [], False
    for m in FIND_ALONE_PIECE.finditer(text + " "):
        quoted = m.group(1) if m.group(1) is not None else m.group(2)
        if m.group(3) is not None:
            if cur:
                words.append(("".join(cur), globbed))
            cur, globbed = [], False
        elif quoted is not None:
            cur.append(_glob.escape(quoted))
        else:
            ch = m.group(4)
            globbed = globbed or ch in "*?"
            cur.append(_glob.escape(ch[1:]) if ch.startswith("\\") else ch)
    for word, globbed in words:
        if not globbed:
            continue
        if "/" in word:
            return False
        try:
            # (R7 fix: and byte by byte, as bash globs in the C locale, where `?` is one byte: `b??????` matched a
            # root file `b[iä]n`, seven bytes but six characters, and find's `-name 'b[iä]n'` matched bin)
            if next(_glob.iglob(word, root_dir=ROOT), None) is not None or \
                    next(_glob.iglob(os.fsencode(word), root_dir=os.fsencode(str(ROOT))), None) is not None:
                return False
        except (OSError, ValueError):
            return False
    return True


def plain_sed(args: list[str]) -> bool:
    """HARN-051 R2 fix: sed run by a find edits only the files it is handed: options of FIND_SED_OPTS and single `s`
    commands with no `e` or `w` flag (`e` runs the pattern space, `w` writes a file it names)."""
    # (R3 fix: and its script given before the match: with no script, or `-e {}`, sed reads the path it is handed
    # as its script, and `src/../arfind .k* -deletere` is `s` with an `e` flag, which ran `find .k* -delete`)
    script = expect = False
    for a in args:
        if expect or a == "{}":
            if expect and not FIND_SED.fullmatch(a) or a == "{}" and not script:
                return False
            script, expect = script or expect, False
        elif a == "-e":
            expect = True
        elif FIND_SED.fullmatch(a):
            script = True
        elif not FIND_SED_OPTS.fullmatch(a):
            return False
    return script and not expect


def find_protected_names() -> set[str]:
    """The names a find's `-name` may not match for find_spared: every basename the guard protects, so a find that
    matches one and removes or writes it is left to the rule (HARN-051 R1 fix). .keelokit, bin, .githooks and what
    .keelokit/bin and .githooks hold (the guard or a hook); the registry and state.toml (protected_why); the ledger's
    corrections file; Claude's settings and `.claude` (claude_settings/claude_dir); and git's internals (git_internal:
    `.git`, `config`, `config.worktree`, `hooks`). Caches aside."""
    names = {".keelokit", "bin", ".githooks", "guard.py", "ledger.py", "doctor.py", "audit.py", "pre-commit",
             "pre-push", "commit-msg", "prepare-commit-msg", "pre-merge-commit", "pre-rebase", "post-checkout",
             "post-merge", "pre-applypatch", "applypatch-msg", "pre-auto-gc", "post-rewrite", "reference-transaction",
             Path(REGISTRY).name, Path(STATE).name, CORRECTIONS_NAME, ".claude", ".git", "config", "config.worktree",
             "hooks"} | SETTINGS_NAMES
    for d in (ROOT / ".keelokit" / "bin", ROOT / ".githooks"):
        try:
            names.update(n for n in os.listdir(d) if not n.startswith("__"))
        except OSError:
            pass
    return names


def name_may_match(pattern: str, names: set[str], fold) -> bool:
    """HARN-051 R1 fix: whether find's `-name`/`-iname` pattern may match a protected name, with find's fnmatch(3)
    glob, not Python's: glibc negates a bracket with `^` as well as `!` (`[^x]in` matches `bin`), and supports POSIX
    classes `[[:alpha:]]` that Python's fnmatch does not. A pattern holding a POSIX class the guard can't evaluate is
    read as a possible match; a `[^…]` negation is rewritten to Python's `[!…]` before matching (only ever widening
    the match, so the find is spared no more than find itself would spare it)."""
    if "[[:" in pattern:
        return True
    # (R2 fix: and glibc's equivalence classes and collating symbols, `[[=b=]]in`, `[[.b.]]in`, which match `bin`; and
    # an -iname holding a character past ASCII, which glibc folds otherwise than Python: `bİn` matched `bin`)
    if re.search(r"\[[=.]", pattern) or (fold("A") != "A" and any(ord(c) > 127 for c in pattern)):
        return True
    pat = pattern.replace("[^", "[!")
    try:
        return any(fnmatch.fnmatchcase(fold(x), fold(pat)) for x in names)
    except re.error:
        return True


def find_starts(words: list[str], end: bool = False):
    """A find's starting points (past -H, -L, -P, -D and -O), or with `end` the index of its expression's first word."""
    i, n = 1, len(words)
    while i < n and (words[i] in ("-H", "-L", "-P") or re.fullmatch(r"-O\d*", words[i]) or words[i] == "-D"):
        i += 2 if words[i] == "-D" else 1
    starts: list[str] = []
    while i < n and not words[i].startswith("-") and words[i] not in ("(", "!", ","):
        starts.append(words[i])
        i += 1
    return i if end else starts


def find_spared(words: list[str]) -> list[str] | None:
    """HARN-051: the words of a find's programs (what -exec and the like run, still judged), when the find can't remove
    .keelokit, its bin or a file of either or of .githooks: every starting point is plainly spelled, neither the harness
    nor inside it nor the guard's marker or the plugin, and either the find runs only readers (FIND_READERS, no
    -delete) or a `-name`/`-iname` before its first action matches none of find_protected_names (an AND chain only:
    each later primary narrows). None: anything else, the find left to the rule as main read it (its starting point `.`
    holds .keelokit)."""
    # (HARN-051 R4 fix: a subshell's close glued to the find's last word, `(cd src && find -name dist -delete)`, is
    # the shell's: read the find without it, as bash does, not as a word find doesn't know)
    if words and (glued := re.fullmatch(r"(-[a-z0-9]+|\+|;)[)&|]+", words[-1])):
        words = words[:-1] + [glued.group(1)]
    starts, i, n = find_starts(words), find_starts(words, True), len(words)
    keelokit, root = os.path.realpath(ROOT / ".keelokit"), os.path.realpath(ROOT)
    # (R5 narrowing: the find is the whole command, find_alone, so nothing on its line moved the shell, uses what it
    # prints or sets PATH: round 2 to 4 read those here)
    extra: set[str] = set()
    for w in starts or ["."]:
        spelled = expand_word(w)
        if re.search(r"[$`*?\[\\{]", spelled) or harness_hit(w) or any(covers(w, d) for d in marker_dirs()) or \
                in_plugin(w) or holds_plugin(w) or re.match(r"~(?:-|\+?\d)", w):
            return None
        real = os.path.realpath(spelled if posixpath.isabs(spelled) else str(ROOT / spelled))
        if real == keelokit or real.startswith(keelokit + "/"):
            return None
        if real == root or root.startswith(real.rstrip("/") + "/"):
            # HARN-051 R1 fix: a start at or above the root holds the root itself and every directory between: a
            # `-name` matching one of their names (`find $PWD -name <project> -exec rm -rf {} +`, `find .. -name
            # <project> …`) removes the whole project, .keelokit with it. The start's own name as find gives it
            # (`.`, `..`, the root's basename for `$PWD`) and each directory below it down to the root are protected.
            extra.add(posixpath.basename(posixpath.normpath(spelled)) or spelled)
            # (R6 fix: and as find names it, unnormalized: `find src/.. -name ..` matched the root itself, `..`, and
            # `-exec chmod -R a-x {} +` took the hooks' execute bit)
            extra.add(posixpath.basename(spelled.rstrip("/")) or spelled)
            extra.update(p for p in posixpath.relpath(root, real).split("/") if p != ".")
            extra.update({ROOT.name, Path(root).name} if real == root and spelled not in (".", "./") else set())
    protected = None
    named = branched = removal = unsafe = False  # a -name that spares the harness seen; an operator; an action that
    ran: list[str] = []                          # may remove; one before any such -name
    while i < n:
        w = words[i]
        if w in ("-name", "-iname") and i + 1 < n:
            pattern = words[i + 1]
            if protected is None:
                protected = find_protected_names() | extra
            fold = (lambda s: s.lower()) if w == "-iname" else (lambda s: s)
            if not re.search(r"[$`\\{]", pattern) and not name_may_match(pattern, protected, fold):
                named = True
            i += 2
        elif w in FIND_TAKES and i + 1 < n:
            i += 2
        elif w in FIND_FLAGS:
            i += 1
        elif w in ("!", "-not") and i + 1 < n and words[i + 1] in ("-name", "-iname") and i + 2 < n:
            i += 3  # HARN-051 R1 fix: a negated -name narrows the AND chain but spares nothing (`! -name x` is all else)
        elif w in ("!", "-not") and i + 1 < n and words[i + 1] in FIND_TAKES and i + 2 < n:
            i += 3  # (R1 fix: `-not -path '*/node_modules/*'` negates that one primary: still an AND chain, no branch)
        elif w in ("!", "-not") and i + 1 < n and words[i + 1] in FIND_FLAGS - {"-prune", "-quit", "-print", "-print0",
                                                                               "-ls"}:
            i += 2  # (R1 fix: a negated test, `-not -empty`; a negated action or operator is read as a branch below)
        elif w in ("-o", "-or", "!", "-not", "(", ")", ","):
            branched, i = True, i + 1  # (a find that runs only readers may branch: nothing it runs removes)
        elif w == "-delete":
            removal, unsafe, i = True, unsafe or not named, i + 1
        elif w in FIND_RUNS and i + 1 < n:
            # its command runs to `;` or `{} +` (a reading that cut the segment's last `;` off: to the end)
            end = next((k for k in range(i + 1, n) if words[k] == ";" or (words[k] == "+" and words[k - 1] == "{}")),
                       n)
            if end == i + 1:
                return None
            program, args = words[i + 1], words[i + 2:end]
            name, built = Path(program).name, bool(re.search(r"[$`]", program))
            plain = not built and ("/" not in program or program.startswith(STD_BINS))  # (R2: `t/grep` is no grep)
            if not plain or name not in FIND_READERS or any(a.startswith(("--pre", "--hostname-bin")) for a in args):
                removal, unsafe = True, unsafe or not named
                # HARN-051 R2 fix: only a program of FIND_WRITERS (sed with plain `s` commands), whose words are each
                # `{}` whole or a word judged below: a word built from `{}` (`{}/../bin`) reaches past the match, and a
                # word naming the harness, the hooks, Claude's directory or git's is left to the rule
                if not plain or name not in FIND_WRITERS or (name == "sed" and not plain_sed(args)):
                    unsafe = True
                # (their first word, a mode or an owner, but none with --reference: R3 fix, `chmod --reference=f
                # .githooks` took the harness for the mode; and no word starting with `.` is a mode)
                mode = name in ("chmod", "chown", "chgrp") and not any(a.startswith("--reference") for a in args)
                # (R8 fix: every word, none taken out as a redirection: in a find alone a `<` or `>` before the
                # program's `;` or `+` is quoted, a word find hands on with the word after it, `-exec chmod 000 {} '>'
                # .claude/settings.json ';'` took Claude's settings away unread)
                for a in args:
                    if a == "{}" or name == "sed" and FIND_SED.fullmatch(a) or \
                            mode and re.fullmatch(r"[-+=ugoarwxXst0-7,]+|\w[\w.-]*(?::[\w.-]*)?", a):
                        mode = False
                        continue
                    if a.startswith("-"):  # (an option; R3 fix: its value glued, `-t.keelokit/bin`, `--target-directory=…`,
                        # and one holding the match or naming a list of files, `xz --files={}`, `zstd --filelist {}`)
                        value = a.split("=", 1)[1] if "=" in a else a[2:] if re.match(r"-[^-]", a) else ""
                        if value and harness_rel(value).split("/")[0] in (".keelokit", ".githooks", ".claude", ".git") or \
                                "{}" in a or a.startswith(("--files", "--filelist")):
                            unsafe = True
                        continue
                    if re.fullmatch(r"[+;)}&|]+", a):  # (a close glued to `+`)
                        continue
                    mode = False
                    # (R6 fix: any word holding the match glued, quoted past find_alone's gate, `'{}n'`, `'{}'.py`:
                    # `.keelokit/bi` + `n` is .keelokit/bin)
                    if "{}" in a and a != "{}" or \
                            harness_rel(a).split("/")[0] in (".keelokit", ".githooks", ".claude", ".git"):
                        unsafe = True
                # HARN-051 R1 fix: -execdir/-okdir run the program in each matched file's own directory, so a
                # relative operand (`-execdir rm -rf bin`, `rm -rf ../bin`) reaches whatever sits beside the match,
                # the harness among it; its path can't be resolved here, so the find is left to the rule. `{}` (the
                # match, judged by the -name filter) and absolute operands (judged below as words) are read as before.
                if w in ("-execdir", "-okdir") and \
                        any(not a.startswith("-") and "{}" not in a and not posixpath.isabs(expand_word(a))
                            for a in words[i + 2:end]):
                    unsafe = True
            ran += words[i + 1:end]
            i = end + 1
        elif (j := past_redirect(words, i, braces=True, pieces=True)) and not w.startswith("-"):
            ran += words[i:j]  # a redirection of find's own output, judged as before
            i = j
        else:
            return None
    return None if unsafe or (removal and branched) else ran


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


def env_s_readings(string: str) -> list[str]:
    """HARN-052 R8: env's -S string as a script, and again with its escapes read as env reads them when it holds
    one: `\\_` (a separator outside quotes, a blank inside them) and `\\t`, `\\n`, `\\r`, `\\f`, `\\v` blanks, `\\c` the
    string's end. Read by shell quoting alone, `env -S'git\\_config\\_core.fsmonitor\\_"rm\\_-rf\\_x"'` was one
    word, its config write unread."""
    if "\\" not in string:
        return [string]
    return list(dict.fromkeys((string, re.sub(r"\\[_tnrfv]", " ", string.split("\\c", 1)[0]))))


def shell_scripts(words: list[str]) -> list[str]:
    """The scripts a command line hands to a shell (`bash -c "…"`, `script -c "…"`), to eval, or to env's -S."""
    shell = next((i for i, w in enumerate(words) if Path(w).name in SHELLS | {"script", "su", "runuser", "sg"}), None)
    scripts = [words[i + 1] for i in range(len(words) - 1)
               if shell is not None and i > shell and re.fullmatch(r"-[a-z]*c[a-z]*", words[i])]
    if shell is not None and Path(words[shell]).name == "sg" and shell + 2 < len(words) and \
            not words[shell + 2].startswith("-"):
        scripts.append(words[shell + 2])  # `sg group command` (HARN-034 round 24)
    env = next((i for i, w in enumerate(words) if Path(w).name == "env"), None)
    for i, w in enumerate(words):
        if env is None or i <= env:
            continue
        if w in ("-S", "--split-string") and i + 1 < len(words):
            scripts += env_s_readings(words[i + 1])
        elif m := re.fullmatch(r"--split-string=(.*)|-[a-zA-Z0-9]*S(.+)", w, re.S):
            scripts += env_s_readings(m.group(1) if m.group(1) is not None else m.group(2))
    if words[:1] == ["eval"]:
        scripts.append(" ".join(words[1:]))
    return scripts


CONFIG_ENV = re.compile(r"(?i)^GIT_CONFIG_(?:KEY_\d+|PARAMETERS)=.*(?:core\.hookspath|include\.|includeif\.)")


INCLUDE_WHY = "QA-2: a config include can change the hooks path; ask the person"
SHELL_KEY_WHY = ("QA-4: a git config key spelled through the shell ($…, `…`) can't be checked (HARN-032); spell the "
                 "key out")


def handed_words(words: list[str], j: int, keep: frozenset[str] = frozenset()) -> bool:
    """HARN-051 R2: a word at words[j], or past a few redirections after it, that the script gets as `$0`, `$1` …
    (R8 fix: a word of `keep`, quoted_ops, is one: `sh -c 'rm -rf "$1"' '2>' .keelokit` removed the harness)
    (R9 fix: a redirection's target only, no pieces: config_problem's words have none, so a handed word equal to the
    target glued to the operator was taken for one, `sh -c 'rm -rf "$0"' <.keelokit .keelokit` removed the harness)"""
    for _ in range(8):  # (bounded: the -c lines of ESC-279 stay linear)
        if j >= len(words):
            return False
        if words[j].startswith("-") or words[j] in keep or \
                not (k := past_redirect(words, j, braces=True)):
            return True
        j = k
    return True


# HARN-051 R10: a script that reads the words handed to it, here or at run time (xargs, find -exec, parallel, env
# -S): a special or positional parameter, `$` before anything but a name, `$(` or `${name` (`$1`, `"$@"`, `$*`, `$#`,
# `${1}`, `${@:2}`, `${#}`, `${!i}`, an escaped `\$1` an eval or trap expands later), BASH_ARGV, /proc/ (its
# cmdline), getopts, or a `for` or `select` with no list (`for x do`, `for x;`), which runs over "$@"
SCRIPT_ARGS = re.compile(r"\$(?![A-Za-z(]|\{[A-Za-z])|BASH_ARGV|BASH_ARGC|/proc/|\bgetopts\b|"
                         r"\b(?:for|select)\s+[A-Za-z_]\w*(?:\s*;|\s+do\b|\s*\Z)|"
                         # (and its standard input read into a variable, as a command: `echo .keelokit | sh -c 'read d;
                         # rm -rf "$d"'`, `mapfile -t a`, `while IFS= read -r l`)
                         r"(?:\A|[;&|(){}\n]|\b(?:do|then|else|while|until|!))\s*(?:[A-Za-z_]\w*=\S*\s+)*"
                         r"(?:builtin\s+|command\s+)?(?:read|mapfile|readarray)\b(?!-)")
# HARN-051 R10: an interpreter's script that reads its argv or its standard input
INTERPRETER_ARGS = re.compile(r"(?i:argv|argf|stdin)|\binput\s*\(|\bgets\b|readline|/dev/(?:fd|stdin)|"
                              r"\b(?:open|read|readFileSync)\s*\(\s*0\b|\$<")
# HARN-051 R11: programs that hand the command they run words at run time, past what the line shows (`xargs -a list sh
# -c ...`, `xargs -I{}` putting them into the script's own text), and a word that sets the environment of the command
# after it (`D=.keelokit sh -c 'rm -rf "$D"'`, env's `NAME=value` or `-SNAME=value`, bash's imported `BASH_FUNC_f%%=`)
RUNTIME_WORDS = {"xargs", "parallel", "fd", "fdfind"}
SETS_ENV = re.compile(r"[A-Za-z_]\w*(?:%%)?\+?=")
# HARN-051 R12: the flags a shell may be given between its name and its -c that make it read no file before the script
# (not -i, -l, --login, --rcfile, --init-file: `bash --rcfile rc -i -c 'rm -rf "$D"'` read D from rc); -o and -O, alone
# or ending a bundle (`-euo pipefail`), take an option's name
SHELL_FLAGS = re.compile(r"[-+][aBCeEfhHkmnpPtTuvx]+|--(?:norc|noprofile|posix)")
# HARN-051 R14: the option names -o may take there, none of which makes a shell read a file: ksh reads ~/.kshrc or $ENV
# with `-o rc`, `-o interactive` (its -E too) and ~/.profile with `-o login_shell` (or `-o login`, a prefix it takes),
# dash reads $ENV with `-o interactive`; and bash's shopt names for -O, but extdebug (the debugger's start file)
SET_OPTIONS = {"allexport", "braceexpand", "errexit", "errtrace", "functrace", "hashall", "histexpand", "history",
               "ignoreeof", "keyword", "monitor", "noclobber", "noexec", "noglob", "nolog", "notify", "nounset",
               "onecmd", "physical", "pipefail", "posix", "privileged", "verbose", "xtrace", "emacs", "vi"}


def shell_flags(words: list[str], shell: str = "") -> bool:
    """HARN-051 R12: the words between a shell and its -c are only SHELL_FLAGS (and -o/-O with an option's name).
    (R14: -o with a SET_OPTIONS name only, -O with any but extdebug, and -E for bash only: ksh reads ~/.kshrc with it)"""
    j = 0
    while j < len(words):
        if shell not in ("bash", "rbash") and words[j].startswith(("-", "+")) and "E" in words[j]:
            return False  # (R14: -E is bash's errtrace, but ksh93's rc: it reads ~/.kshrc, and sh may be ksh)
        if re.fullmatch(r"[-+][aBCeEfhHkmnpPtTuvx]*[oO]", words[j]) and j + 1 < len(words) and \
                (words[j + 1] in SET_OPTIONS if words[j].endswith("o") else
                 re.fullmatch(r"\w+", words[j + 1]) and words[j + 1] != "extdebug"):
            j += 2
        elif SHELL_FLAGS.fullmatch(words[j]):
            j += 1
        else:
            return False
    return True


# HARN-051 R13: the words a -c script's program may have before it on its line, none of which hands the script data. A
# runner of another name may read a file into its environment (`dotenv run` reads .env, a JavaScript package manager's
# exec sets the package's name from its manifest) or feed its input from later on the line (`coproc bash -c 'rm -rf
# "$(head -n1)"' && echo .keelokit >&"${COPROC[1]}"`); timeout takes its duration. And zsh reads ~/.zshenv first
PLAIN_RUNNERS = {"env", "sudo", "nice", "nohup", "time", "command", "exec", "timeout", "!"}
# HARN-051 R14: and python, which runs the .pth files and usercustomize of its site directories (the user's under
# ~/.local, a project's .venv) and imports the project's own modules before the script's (`python3 -c 'import os;
# os.system("rm -rf $D")'` with D set by a .pth file); and a program or runner named by a path, which must be a system
# one: `./bash`, `bin/sh` or a file at an absolute path elsewhere are the project's own, which may set the script's data
RC_PROGRAMS = re.compile(r"zsh|python[0-9.]*")  # (R13: zsh; R14: python)
SYSTEM_BINS = ("/bin/", "/usr/bin/", "/usr/local/bin/", "/sbin/", "/usr/sbin/", "/usr/local/sbin/", "/opt/homebrew/bin/")


def system_word(word: str) -> bool:
    """HARN-051 R14: a program word that is a bare name or a path in a system directory, with no `..`."""
    return "/" not in word or word.startswith(SYSTEM_BINS) and ".." not in word.split("/")


def plain_runners(words: list[str]) -> bool:
    """HARN-051 R13: the words before a -c script's program are only PLAIN_RUNNERS, by name or absolute path, and
    timeout's duration."""
    j = 0
    while j < len(words):
        name = Path(words[j]).name
        if name not in PLAIN_RUNNERS or not system_word(words[j]):  # (R14: a system path, not any absolute one)
            return False
        timed = name == "timeout" and j + 1 < len(words) and re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", words[j + 1])
        j += 2 if timed else 1
    return True


def outer_built(segment: str) -> frozenset[str]:
    """HARN-051 R10: the words of the segment, as shlex hands them on, that hold a `$name`, `${`, `$(` or a backquote
    outside single quotes and unescaped: a part the shell running the segment builds before any program gets the word.
    A `-c` script so spelled is built by that shell, as `bash -c "$S"` is: `S='rm -rf .keelokit'; bash -c "$S;"`
    removed the harness."""
    out: set[str] = set()
    for w in raw_words(segment) if "$" in segment or "`" in segment else ():
        quote, i = "", 0
        while i < len(w):
            c = w[i]
            if c == "\\" and quote != "'":
                i += 2
                continue
            if quote == "'":
                quote = "" if c == "'" else quote
            elif c == "`" or c == "$" and re.match(r"[A-Za-z_{(]", w[i + 1:i + 2]) or not quote and c in "{*?[":
                # (R11: and a brace list or a glob bash expands, `bash -c {,'rm -rf .keelokit; : $HOME'}`)
                out.update(shell_words(w))
                break
            elif c == '"':
                quote = "" if quote else '"'
            elif c == "'" and not quote:
                quote = "'"
            i += 1
    return frozenset(out)


# HARN-051: programs whose `-c` takes a script or a query, never git's config (config_problem, script_c)
SCRIPT_C = SHELLS | {"script", "su", "runuser", "sg", "psql", "mysql", "sqlite3"}


def script_c(words: list[str], i: int, keep: frozenset[str] = frozenset(),
             built: frozenset[str] = frozenset(), alone: bool = True) -> bool:
    """HARN-051: the `-c` at words[i] hands a script to a shell or an interpreter (SCRIPT_C, INTERPRETERS) named
    before it with no git after that program, and the script names no git: config_problem reads no git config key in
    it (a shell's script is judged as a command of its own, ESC-287). Anything else, a `-c` read as git's, as before:
    a program further back than three words, too.
    (R10: and a script handed words, here or at run time, or built by the shell running the line, read as before)
    (R11: and one not `alone` on its line, or run by a program given an option, an assignment or a runner, too)"""
    if re.search(r"(?i)git", words[i + 1]) or \
            re.fullmatch(r"\$\w+|\$\{[^}]*\}|\$\(.*\)|`.*`", words[i + 1].strip(), re.S):
        return False  # (and a script that is one expansion, `bash -c "$S"`, the whole script built: read as before)
    # (R10: round 9 read a shell's script with its handed words in place, and each new reading of bash's let
    # something through: a bare `$@` splits and globs them, `bash -c '$@' _ 'rm -rf .keelokit'`, a `for x do` or a
    # function reads them past it, `.env_prod` or a word glued to the script's text named what it protects, su and
    # xargs hand words too, `echo .keelokit | xargs sh -c 'rm -rf "$0"'`. So a script handed words on the line (R2:
    # `sh -c 'rm -rf "$1"' _ .keelokit`), one that reads its parameters, SCRIPT_ARGS, whoever hands them, or one the
    # line's shell builds, `bash -c "true; $S"`, is read as before, as main reads it)
    if handed_words(words, i + 2, keep) or SCRIPT_ARGS.search(words[i + 1]) or words[i + 1] in built or \
            SCRIPT_ARGS.search(re.sub(r"['\"\\]", "", words[i + 1])):  # (R11: `g""etopts`, `/pro""c/`, as bash runs it)
        return False
    for k in range(i - 1, max(-1, i - 5), -1):  # (the program right before, past up to three of its options: linear)
        w = words[k]
        name = Path(w).name
        if "git" in name.lower() or re.search(r"[$`]", w):
            return False
        if name in SCRIPT_C or INTERPRETERS.fullmatch(name):
            # (R11: a script gets data from its line in more ways than words: its standard input, `echo .keelokit | sh
            # -c 'rm -rf $(cat)'`, `<<<`; the environment its command or an earlier one sets, `D=.keelokit sh -c 'rm
            # -rf "$D"'`, `export D=...;`, `cd`'s OLDPWD, a sourced file, an imported function; a function or a loop
            # that runs it after that; the directory a runner's option moves it to, `env -C .keelokit sh -c 'rm -rf
            # bin; : $HOME'`; words a runner hands at run time, `xargs -a list -I{} sh -c 'rm -rf {}; : $HOME'`. A list
            # of the ways a script reads them misses some (`$(env | grep ...)`, `ps -o args=`), so a script is read as
            # before, as main reads it, unless it is `alone`: the line's first command, at the top (not a -c script's,
            # an eval string's or a substitution's), with no `;`, newline, function, `<` or `>(` on the line, and run by
            # a program given no option, assignment or runner before it)
            # (R12: and a word before the program that the line's shell builds, a glob or a brace list, `env D?.keelokit
            # bash -c 'rm -rf "$D"'` beside a file named `D=.keelokit`; and a shell given more than SHELL_FLAGS between its
            # name and its -c, which may read a file into its environment before the script runs)
            # (R13: and a word before it that is no PLAIN_RUNNERS, `dotenv run`, `coproc`, a package manager's exec, which
            # may hand the script data; and zsh, which reads ~/.zshenv first)
            # (R14: and python, which reads its site's .pth files first; a program named by a path out of the system's
            # directories, `./bash`; and a shell option that reads a startup file, ksh's -E or `-o rc`, `-o interactive`)
            if not alone or any(x.startswith("-") or SETS_ENV.search(x) or x in built or Path(x).name in RUNTIME_WORDS
                                for x in words[:k]) or not plain_runners(words[:k]) or RC_PROGRAMS.fullmatch(name) or \
                    not system_word(w) or \
                    (name in SCRIPT_C - {"psql", "mysql", "sqlite3"} and not shell_flags(words[k + 1:i], name)):
                return False
            # (R10: and an interpreter's script that reads its argv or its input, `python3 -c 'import os,sys;
            # os.system(sys.argv[1])'`, read as before)
            return not (INTERPRETERS.fullmatch(name) and INTERPRETER_ARGS.search(words[i + 1]))
    return False


def config_problem(cmd: str, nested: bool = False) -> str | None:
    """ESC-287: what a git config change says, wherever it is made (`-c k=v`, `git config k v`, GIT_CONFIG_* in the
    environment): the hooks path, an include (a file that can set it), an alias that skips the hooks, a `+` push
    refspec (a force-push).
    (HARN-051 R11: `nested`, the command is a script, an eval string or a substitution another command runs)"""
    parts = segments(cmd)
    # (HARN-051 R11: a -c script alone on its line: the hook's own command, in its first command, no input fed on the
    # line, nothing that runs it later after a `;` or a newline (a loop's condition), or a function that holds it; a
    # pipe, `&&` or `||` after it only runs after it starts)
    alone = not nested and "<" not in cmd and ">(" not in cmd and \
        not re.search(r"[;\n]|\(\s*\)|\bfunction\b", unquoted(cmd))
    first = next((k for k, s in enumerate(parts) if s.strip()), 0)
    for at, segment in enumerate(parts):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        pairs, heads, built, envs = [], None, None, set()
        for i, w in enumerate(words):
            if CONFIG_ENV.match(w) or (w.lower().startswith("git_config_") and "hookspath" in w.lower()):
                return "QA-2: don't override the hooks path (through git's config environment either)"
            if re.match(r"(?i)GIT_CONFIG_(?:KEY_\d+|PARAMETERS)=.*[$`]", w):
                return SHELL_KEY_WHY
            if re.match(r"(?i)GIT_CONFIG_(?:KEY_\d+|PARAMETERS)=", w) and \
                    re.search(r"(?i)keelokit\.allowtamper", re.sub(r"[\\'\"\s]", "", w)):
                return "QA-4: only a human may allow a skipped test or silenced check (through git's config environment either)"
            if w in ("-c", "--config-env") and i + 1 < len(words):
                if heads is None:  # (the shells and interpreters of the segment, found once: linear)
                    heads = {k for k, x in enumerate(words)
                             if (n := x.rsplit("/", 1)[-1]) in SCRIPT_C or INTERPRETERS.fullmatch(n)}
                if w == "-c" and any(k in heads for k in range(i - 4, i)) and \
                        script_c(words, i, quoted_ops(segment),
                                 built := outer_built(segment) if built is None else built, alone and at == first):
                    continue  # HARN-051: a shell's or an interpreter's script (`sh -c 'echo $A'`), no git config
                pairs.append(words[i + 1].partition("=")[::2])
            elif w.startswith("--config-env="):
                pairs.append(w[len("--config-env="):].partition("=")[::2])
                envs.add(len(pairs) - 1)
            elif len(cw := w.partition("=")[0]) >= 4 and "--config".startswith(cw):
                # HARN-052: clone's --config, which writes the new repository's config (`git clone --config k=v`;
                # R3: abbreviated as git takes it, `--conf`)
                if "=" in w:
                    pairs.append(w.partition("=")[2].partition("=")[::2])
                elif i + 1 < len(words):
                    pairs.append(words[i + 1].partition("=")[::2])
            if w == "--config-env" and i + 1 < len(words):
                envs.add(len(pairs) - 1)
        # HARN-052 R4: the config subcommand's index, git's own options skipped as git reads them, so an option's
        # value that is the literal `config` (`git --namespace config … config …`) is not taken for the subcommand and
        # a read option of the outer git (`--get`) is not read as this config call's (which short-circuited the rule)
        # (R5: each word named git in turn, not only the first: the first may be another program's option value, `env
        # -u git git config remote.origin.push +main`, `sudo -u git git …`; a word an earlier git took as its options'
        # is skipped, so it stays linear)
        ci, covered = len(words), 0
        for gi, w in enumerate(words if "config" in words else ()):  # (no `config` word, no config call: skip the walk)
            if gi >= covered and Path(w).name == "git":
                covered = git_sub_index(words, gi)
                if covered < len(words) and words[covered] == "config":
                    ci = covered
                    break
        if ci < len(words) and words[ci] == "config" and not config_reads(words[ci + 1:]):
            after = words[ci + 1:]
            # (HARN-049: and with the redirections bash takes out of git's words skipped, `git config >|f alias.x …`)
            for kept in dict.fromkeys((tuple(after), tuple(without_redirects(after)))):
                rest = [w for w in kept if not w.startswith("-")]
                if rest:
                    pairs.append((rest[0], rest[1] if len(rest) > 1 else ""))
                if not any(r[:1] in (["get"], ["list"]) for r in config_positionals(list(kept))[:1]):
                    pairs += config_pairs(list(kept))  # HARN-052 S2: the key where git reads it, past an option's value
        if ci < len(words) and words[ci] == "config" and \
                any(w in ("--remove-section", "--rename-section") for w in words):
            section = next((w for w in words[ci + 1:] if not w.startswith("-")), "")
            if section.lower() == "core":
                return "QA-2: the hooks path is the person's to set (removing [core] removes it)"
        for n, (key, value) in enumerate(pairs):
            k = key.lower()
            if any(c in k for c in "$`"):
                return SHELL_KEY_WHY
            if why := program_value_problem(key, value, n in envs):  # HARN-052 S1
                return why
            if k == "core.hookspath":
                return "QA-2: the hooks path is the person's to set"
            if k.startswith(("include.", "includeif.")):
                return INCLUDE_WHY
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
                    "--exec-path", "--super-prefix", "--list-cmds",
                    "--shallow-file"}  # (HARN-052 R5: git takes its value apart, `git --shallow-file x push`)


@functools.lru_cache(maxsize=1 << 16)  # (HARN-046: the same segment comes back in every reading of a long line)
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
            while i < len(words) and (words[i].startswith("-") or REDIRECT_OP.match(words[i])):
                if m := REDIRECT_OP.match(words[i]):  # HARN-049: a redirection, and its target when apart
                    i += 2 if m.end() == len(words[i]) else 1
                    continue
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
    else:  # `$PATH` as written: `$Path` is another, empty variable to bash and zsh (HARN-034, round 1)
        added = next((value[len(p):] for p in ("$PATH:", "${PATH}:") if value.startswith(p)), None)
        if value in ("$PATH", "${PATH}"):
            return True
    # An entry is absolute, under the home, or an expansion (`$(go env GOPATH)/bin`, `$GOBIN`); never empty or bare
    # relative, which name the current directory.
    return added is not None and all(e.startswith(("/", "~/", "$")) and e not in ("$PATH", "${PATH}")
                                     for e in added.split(":"))


def risky_assignment(name: str, op: str, value: str | None) -> str | None:
    """Why setting this variable for a hook-running git is refused (value None: set by a loop or unset), or None. The
    name in any case: Windows reads environment names so (`Path`), and zsh ties `path` to PATH (HARN-034)."""
    name = name.upper()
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


# Words before a command that leave its assignments lasting as they are: reserved words, a brace group, and the
# builtins that run the rest as a command of this shell.
LEADING = {"{", "}", "(", ")", "then", "do", "else", "elif", "if", "while", "until", "!", "time", "builtin", "command",
           "eval"}
FUNCTION_DEF = re.compile(r"(?:^|[\s;&|(){}])(?:function\s+[\w.-]+|[\w.-]+\s*\(\s*\))")


def without_heredoc_bodies(cmd: str, seal: bool = True, drop: bool = False, mode: int = 0,
                           in_place: bool | int = True, join: bool = True) -> str:
    """The command with each heredoc's body dropped (a document or a file it writes), unless a shell or eval reads
    it as a script: then the body joins the line that feeds it. HARN-041 round 12: the heredocs are the ones the
    lexer finds (heredoc_pieces), so a `<<` in quotes, a comment, arithmetic or a here-string starts none."""
    pieces = heredoc_pieces(cmd, seal, mode)
    if len(pieces) == 1:
        return cmd
    # Round 13: a receiver anywhere outside the bodies (a shell on another line, in a group, after a pipe) may read
    # any of them as its script, so every body stays, as scan_text keeps them (stricter, never looser); main's join
    # below still takes the bodies of a line whose first start follows a shell word.
    keep = not drop and body_reader("".join(t for t, op in pieces if op < 0), True)
    out: list[str] = []
    line_first: dict[int, int] = {}  # a start line's first heredoc start: the words before it feed every body
    line_tests: dict[int, tuple[bool, bool, bool]] = {}  # round 20: each start line's tests, read once (not per body)
    for text, op in pieces:
        if op < 0:
            out.append(text)
            continue
        start = cmd.rfind("\n", 0, op) + 1
        first = line_first.setdefault(start, op)
        if (tests := line_tests.get(start)) is None:
            # A shell or eval before the first start reads every body of the line as its script (stricter, never looser).
            words = cmd[start:first].split()
            # (round 20: in_place 3 reads the line with its `$(…)`, backquotes and `$'…'` blanked, so a quote inside
            # one, `"$(echo "'")"`, leaves no quote open for open_quote to close at the line's start)
            line = cmd[start:first] if in_place not in (3, 4) else substitutions_blanked(cmd[start:first])
            tests = line_tests[start] = (
                in_place in (2, 3, 4) and all(any((u := re.sub(r"[\"'\\]", "", w)) == "." or
                                               Path(u).name in {"eval", "source"} for w in last_command(head).split())
                                           and (join or sourcing_command(last_command(head)))
                                           for head in dict.fromkeys((line, open_quote(line) + line))),
                any(Path(w).name in SHELLS | {"eval", "source", "."} for w in words),
                bool(in_place) and any(Path(w).name in {"eval", "source"} for w in last_command(cmd[start:first]).split()))
        if tests[0]:
            if in_place == 4 and op == first and out:
                # HARN-046 (HARN-041 round 21's gap): the start line too as the test read it, its substitutions blanked
                # (a quote inside one, `"$(printf %s "'")"`, stayed open in the emitted line and met a quote in the body
                # read in place, `x='` … `'`, so the body's lines between were quoted text)
                eol = cmd.find("\n", op) + 1 or len(cmd)
                written = cmd[start:eol]
                if out[-1].endswith(written):
                    # (round 1: the whole line, after its `<<` too: `<<B "$(printf %s "'")"`, `<<B; true "$(…)"`)
                    out[-1] = out[-1][:-len(written)] + substitutions_blanked(written)
            # (round 19: `"."`, `'.'`, `\.`, `\source` and `so""urce` too, as bash reads those words)
            # round 18: read by this shell's source, eval or `.`: the body as the lines it runs, in place and not joined to
            # its line, its own heredocs' bodies dropped (a quote in one of those, or in the joined line, hid them)
            out.append(without_heredoc_bodies(text, seal, True, mode))
        elif tests[1] and (join or tests[2]):  # (R4: `join` False, a body no source, eval or `.` reads is dropped)
            if out and out[-1].endswith("\n"):  # the script is that command's: one segment with it
                out[-1] = out[-1][:-1]
            out.append(" " + text.rstrip("\n").replace("\n", " ") + "\n")
            if tests[2]:
                out.append(text)  # round 16: read by this shell's source or eval, its settings last: in place too
        elif keep:
            out.append(text)
    return "".join(out)


SOURCING_SKIP = {"!", "time", "command", "builtin", "{", "(", "then", "do", "else", "elif", "if", "while", "until", "--", "-p"}
SOURCING_OPENERS = {"coproc", "case", "select", "for", "function", "exec", "[[", "[", "test"}  # R4: read as before


def sourcing_command(text: str) -> bool:
    """R4: the command's own word is `.`, source or eval (after assignments, redirections and their targets, `!`, time,
    command, builtin, openers and reserved words): it reads the body. sourced_in_place reads only such a body in place,
    not one fed to a command that merely has a `.` among its arguments (`gh pr create --title "Fix ." --body-file -`,
    `docker build -f- .`), where the location rule read the body's prose as the script's lines."""
    for closing in ("", '"', "'"):  # its words as the shell splits them; a quote the line leaves open closed at its end
        try:
            words = shlex.split(text.replace("\\\n", "") + closing, posix=True)  # a continued line joined
            break
        except ValueError:
            continue
    else:
        return True  # unread: as before, any `.`, source or eval word counts
    k = 0
    while k < len(words):
        w = words[k]
        u = re.sub(r"[\"'\\]", "", w)
        # (HARN-047: a named descriptor's too, `{fd}> f`, HARN-046 round 5)
        if re.fullmatch(r"(?:[0-9]*|\{\w+\})(?:[<>]+[&|]?|&>>?)", u):  # a redirection whose target is the next word
            k += 2
        elif u in SOURCING_SKIP or ASSIGNMENT.fullmatch(w) or re.fullmatch(r"(?:[0-9]*|\{\w+\})(?:[<>]+[&|]?|&>>?)\S+", u):
            k += 1
        elif u in SOURCING_OPENERS or u.endswith(")"):  # a construct whose commands follow in it: as before, any word counts
            return True
        elif u != "." and not re.fullmatch(r"[\w./:@%,-]+", u):  # not a plain name (`a[1]=x`, split `a[1 + 1]=x`): read on
            k += 1
        else:
            # (a substitution before it may hold blanks shlex splits at, `x=$(echo a b) . f`: as before, any word counts)
            return u == "." or Path(u).name in {"eval", "source"} or any(q in " ".join(words[:k]) for q in ("$(", "`", "${", "<(", "("))
    return False


def sourced_in_place(cmd: str) -> list[str]:
    """HARN-046 round 1: env_problem's readings of a body that `.`, source or eval reads, in place (in_place 2, 3 and
    4), for the location rule too: an export in such a body counts for the lines after it, and a quote on the sourcing
    line or in the body hides nothing once the line's substitutions are blanked (each distinct text once)."""
    bare = re.sub(r"[\"'\\]", "", cmd)
    if "<<" not in cmd or not ("eval" in bare or "source" in bare or re.search(r"(?<![^\s;&|(){}])\.\s", bare)):
        return []
    modes = (2, 3, 4) if "$(" in cmd or "`" in cmd or "$'" in cmd else (2,)
    # (R4: without main's join of a body to a line that holds a shell word anywhere, `source .venv/bin/activate && git
    # commit -F - <<'EOF'`: the location rule read a message's `export PATH=…` and later words as that line's command)
    texts = [without_heredoc_bodies(cmd, seal, True, mode, k, False) for k in modes for seal, mode in ((True, 0), (False, 1))]
    return [t for t in dict.fromkeys(texts) if t != cmd]


HEREDOC_START = re.compile(r"<<(-?)[^\S\n]*(['\"]?)([\w.-]+)\2")


def substitutions_blanked(text: str) -> str:
    """Round 20: the text with each `$(…)`, `` `…` `` and `$'…'` as one word `_`, nested quotes read inside them as bash
    reads them (an unended one blanks the rest)."""
    out, quote, i = [], "", 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        elif c == "$" and text[i + 1:i + 2] == "(" or c == "`" or (c == "$" and text[i + 1:i + 2] == "'" and not quote):
            out.append("_")
            i = substitution_end(text, i + (c == "$"))
            continue
        elif c in "'\"" and (not quote or quote == c):
            quote = "" if quote else c
        out.append(c)
        i += 1
    return "".join(out)


def substitution_end(text: str, i: int) -> int:
    """Round 20: the index after the `)`, backquote or `'` that ends the substitution or `$'…'` opened at text[i]."""
    opener = text[i]
    if opener == "'":  # `$'…'`: a backslash escapes the next character
        while (i := i + 1) < len(text) and text[i] != "'":
            i += text[i] == "\\"
        return i + 1
    if opener == "`":
        while (i := i + 1) < len(text) and text[i] != "`":
            i += text[i] == "\\"
        return i + 1
    depth, quote = 0, ""
    while i < len(text):
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            i += 1
        elif c == "$" and text[i + 1:i + 2] == "(" and quote == '"' or c == "`":
            i = substitution_end(text, i + (c == "$")) - 1
        elif c in "'\"" and (not quote or quote == c):
            quote = "" if quote else c
        elif not quote and c == "(":
            depth += 1
        elif not quote and c == ")":
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    return i


def open_quote(text: str) -> str:
    """Round 19: the quote a line leaves open, read as last_command reads it: the line then began inside that quote (a
    message's last line, `body" && git add . && git commit -F - <<'EOF'`), so its last command is read again with the
    quote closed at its start ("" when none is left open)."""
    quote, i = "", 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            i += 1
        elif c in "'\"" and (not quote or quote == c):
            quote = "" if quote else c
        i += 1
    return quote


def last_command(text: str) -> str:
    """Round 15: the command the end of the text belongs to: after the last `;`, `&`, `|`, `&&` or `||` outside quotes
    and parentheses (`sh x.sh && git commit -m "$(cat <<'EOF'` feeds cat, not sh; `eval "$(true; cat <<B` feeds eval)."""
    start, depth, quote, i = 0, 0, "", 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            i += 1
        elif c in "'\"" and (not quote or quote == c):
            quote = "" if quote else c
        elif c == "(" and quote != "'":
            depth += 1
        elif c == ")" and depth:
            depth -= 1
        elif not quote and not depth and c in ";&|" and not (i and text[i - 1] in "<>" or text[i + 1:i + 2] == ">"):
            start = i + 1  # a redirection's `>&`, `&>`, `>|` separates nothing
        i += 1
    return text[start:]


def line_heredoc_join(cmd: str) -> str:
    """Round 14: main's join of the heredocs a shell, eval or source reads (a line's `<<` starts, each body ended by its
    delimiter line, as main reads them): only those lines, each with its bodies. env_problem also reads them, so a
    setting for a shell that reads git from a heredoc is never let through where main refused it, even where the lexer
    left that heredoc unread (round 13's seal, a quote or backtick it read as open)."""
    out: list[str] = []
    lines, i = cmd.split("\n"), 0
    while i < len(lines):
        line = [lines[i]]
        i += 1
        starts = list(HEREDOC_START.finditer(line[0]))
        to_shell = bool(starts) and any(Path(w).name in SHELLS | {"eval", "source", "."}
                                        for w in last_command(line[0][:starts[0].start()]).split())
        for m in starts:
            end = m.group(3)
            while i < len(lines) and (lines[i].lstrip("\t") if m.group(1) else lines[i]) != end:
                if to_shell:
                    line.append(lines[i])
                i += 1
            i += 1
        if to_shell:
            out.append(" ".join(line))
    return "\n".join(out)


# (HARN-052 R6: and bash's named descriptor, `{fd}>/dev/null`, which may stand between git's, cd's or env's options)
REDIRECTION = re.compile(r"^(?:[0-9&]*|\{[A-Za-z_][A-Za-z0-9_]*\})(?:<<<|<<|>>|<>|>\||[<>])&?")
# A redirection word (`2>&1`, `>|f`, `&>>f`, `{fd}>f`), its target glued or not, for the word-based git readers.
REDIRECT_OP = re.compile(r"(?:[0-9]*|\{\w+\}|&)[<>]+[&|]?")
PLAIN_REDIRECT_OP = re.compile(r"(?:[0-9]*|&)[<>]+[&|]?")  # (no `{name}`: a brace keeps each reader's own rule)


def without_redirects(words: list[str]) -> list[str]:
    """HARN-049: git's words with each redirection (past_redirect, `{name}>` too) taken out, as bash takes them out."""
    out, i = [], 0
    while i < len(words):
        if not words[i].startswith("-") and (j := past_redirect(words, i, braces=True)):
            i = j
            continue
        out.append(words[i])
        i += 1
    return out


# WRITE_CMD without the redirection operator: a program that writes the files it names
WRITE_NAMED = re.compile(r"\btee\b|\bcp\b|\binstall\b|\bmv\b|\bsed\s+-i|\bperl\s+-[a-z]*i|\btruncate\b|\brm\b|\btouch\b|"
                         r"\bln\b|\bdd\b")


def redirect_targets(words: list[str], keep: frozenset[str] = frozenset()) -> list[str]:
    """HARN-051: the words of each redirection that may write (an operator holding `>`, `<>` included, or words holding
    an expansion or a backquote), its target and pieces with it; every word when another word holds a `>` (an operator
    glued to the word before it, `a>f`, which no reader here takes apart). (R8 fix: a word of `keep`, quoted_ops, is no
    redirection: `cat f.txt \\> > .claude/settings.json` wrote the settings, its target read as the escaped `>`'s)"""
    out, i = [], 0
    while i < len(words):
        if not words[i].startswith("-") and words[i] not in keep and \
                (j := past_redirect(words, i, braces=True, pieces=True)):
            # (R3 fix: and a `>` glued inside any word of it, `</dev/null>settings.json` after a cd)
            if ">" in (REDIRECT_OP.match(words[i]) or [""])[0] or any(re.search(r"[$`>]", x) for x in words[i:j]):
                # (R2 fix: and each piece of a word cut at another redirection glued to it: `echo x >
                # .claude/settings.json</dev/null` wrote the settings, its target read as one word with `</dev/null`)
                out += words[i:j] + [p for x in words[i:j] if re.search(r"[<>]", x.lstrip("0123456789&<>|"))
                                     for p in re.split(r"[<>&|;()]+", x) if p]
            i = j
            continue
        if ">" in words[i]:
            return words
        i += 1
    return out


# Programs that read the files they name and write none (their output goes where a redirection sends it).
SHELL_READERS = FIND_READERS | {"jq", "yq", "less", "more", "test", "[", "bat", "od", "xxd", "hexdump", "nl", "tac"}
# (R2 fix: the options that make a reader write a file it names: `yq -i`, `xxd -r in out`, `less -o log`; and run a
# program on each file, `rg --pre=PROG`)
READER_WRITES = {"yq": re.compile(r"-[a-zA-Z]*i\S*|--in-place\S*"), "xxd": re.compile(r"-[a-zA-Z]*r\S*|-revert"),
                 "less": re.compile(r"-[a-zA-Z]*[oO]\S*|--(?:log|LOG)-file\S*"),
                 "rg": re.compile(r"--pre\S*|--hostname-bin\S*")}


def reader_targets(words: list[str], segment: str, line: str = "") -> list[str] | None:
    """HARN-051: for a segment whose command is a reader (SHELL_READERS, spelled out) and that names no program that
    writes (WRITE_NAMED), the words its redirections may write (redirect_targets); None for any other segment, whose
    every word a rule reads as a write target as before."""
    head = harness_command_words(words)[:1]
    if not head or re.search(r"[$`]", head[0]) or Path(head[0]).name not in SHELL_READERS or \
            WRITE_NAMED.search(unquoted(segment)) or \
            (pat := READER_WRITES.get(Path(head[0]).name)) and any(pat.fullmatch(w) for w in words[1:]) or \
            Path(head[0]).name == "rg" and "RIPGREP_CONFIG_PATH" in (line or segment):
        return None  # (R2 fix: READER_WRITES; R3 fix: rg reads `--pre` from the file RIPGREP_CONFIG_PATH names)
    # (R9 fix: and a segment that runs a command of its own, a command substitution, backquotes or a process
    # substitution, quoted or not: what that command writes is no redirection of the reader's, `cat <(sort -o
    # .claude/settings.json f.txt) 2>/dev/null` and `cat f.txt > >(sort -o .claude/settings.json)` wrote the settings;
    # and a `<(...)` is an operand, not a redirection, `xxd <(:) .claude/settings.json 2>/dev/null` wrote the dump there)
    if re.search(r"\$\(|`|[<>]\(", segment):
        return None
    # (R8 fix: and xxd handed a second operand, which it writes the dump to, `xxd [infile [outfile]]`: `xxd f.txt
    # .claude/settings.json 2>/dev/null` wrote the settings; an option's value counts as an operand, toward refusing)
    keep = quoted_ops(segment)
    if Path(head[0]).name == "xxd":
        after = words[words.index(head[0]) + 1:] if head[0] in words else words
        if len([w for w in plain_redirects_out(after, keep) if w == "-" or w[:1] != "-"]) > 1:
            return None
    out = redirect_targets(words, keep)
    if any("`" in w or "$(" in w for w in out):
        return None  # (R3 fix: a target a command substitution builds, `> `echo settings.json`` after a cd)
    # (R2 fix: a target in a hidden directory or named like a harness file is read the way main reads the segment, every
    # word a target: `cat .claude/settings.json > .keelokit/bin/guard.py`, `cd .githooks && … > pre-commit`)
    return None if any(harness_like_target(w) for w in out) else out


HARNESS_FILE_NAMES = {"guard.py", "doctor.py", "audit.py", "ledger.py", "settings.json", "settings.local.json", "config",
                      "critical.toml", "guard-allow.toml", "state.toml", "profile.toml", "risky.toml", "exceptions.toml",
                      "rules.local.toml", "answers.yml", "commit-msg", "prepare-commit-msg", "applypatch-msg"}


def harness_like_target(word: str) -> bool:
    """HARN-051 (R2 fix): a redirection's target under a hidden directory or named like a harness or hook file, which a
    `cd` before it may have moved into .keelokit, .githooks, .git or .claude."""
    parts = re.sub(r"^[0-9]*[<>&|]+", "", word).split("/")
    return any(p.startswith(".") and p not in (".", "..") for p in parts[:-1]) or parts[-1] in HARNESS_FILE_NAMES or \
        bool(re.fullmatch(r"(?:pre|post)-[a-z-]+", parts[-1]))


def plain_redirects_out(words: list[str], keep: frozenset[str] = frozenset()) -> list[str]:
    """HARN-051: words with each redirection taken out, its target and the pieces with_pieces added after it too
    (past_redirect), unless a word of it holds an expansion or a backquote (a target the shell builds stays a word);
    (R8 fix) a word of `keep`, quoted_ops, is no redirection."""
    out, i = [], 0
    while i < len(words):
        if not words[i].startswith("-") and words[i] not in keep and \
                (j := past_redirect(words, i, braces=True, pieces=True)) and \
                not any(re.search(r"[$`]", x) for x in words[i:j]):
            i = j
            continue
        out.append(words[i])
        i += 1
    return out


def past_redirect(words: list[str], i: int, braces: bool = False, pieces: bool = False) -> int | None:
    """HARN-049: where git's words go on past the redirection at words[i] (its target too, when apart, and with
    `pieces` the pieces with_pieces added after it), or None when words[i] is none: bash takes it out of git's words,
    so a reader of git's options and subcommand skips it. (Each reader stopped there before, at a word no subcommand:
    never looser.) A `{name}>` one only with `braces`, for a reader that adds this reading to its own. (Round 1: the
    pieces only where with_pieces made them: a plain next word equal to a glued target is a word of its own.)"""
    w = words[i]
    m = (REDIRECT_OP if braces else PLAIN_REDIRECT_OP).match(w)
    if not m or ("{" in w and not braces):
        return None
    j = i + 1
    for piece in (p for p in re.split(r"[()<>;&|`{}]", w) if p and pieces):
        if j < len(words) and words[j] == piece:
            j += 1
        else:
            break
    # (round 4: an operator whose target stands apart past its own pieces, `2>` then `2` then the target)
    return j + 1 if m.end() == len(w) else j

# HARN-049: what makes the word readers (shlex) read a redirection otherwise than bash: an operator glued to the word
# before it (`rm>f`, `git>|f`; bash ends the word there unless it is all digits, an fd), a target holding a quote, an
# escape or an expansion anywhere (`>|'a b'` is one word to shlex, and a word holding a blank is dropped; round 3:
# `>o$(true)`), a duplication whose word starts with `-`, a redirection right after a git option that takes a value
# (round 1: `git -C 2>&1 . push`).
REDIRECT_GATE = re.compile(r"<<-[ \t]|[^\s0-9<>&|;(){}][<>]|[^\s<>&|;(){}]&>|[<>][&|]?[ \t]*[^\s;&|()<>'\"\\$`]*+['\"\\$`]"
                           r"|(?<![&\\])[<>]&[ \t]*-"
                           rf"|\s-{GIT_TAKES}[ \t]*(?:[0-9]+|\{{\w+\}}|&)?[<>]")
REDIRECT_OPS = ("&>>", "&>", "<<<", "<<-", "<<", "<>", ">>", ">|", ">&", "<&", ">", "<")


def quoted_end(text: str, i: int) -> int:
    """Where the quote, escape or expansion that starts at text[i] ends (one past it), roughly as bash ends it: an
    escape, '…', $'…', "…" (escapes skipped), `…`, ${…} and $(…) (nesting counted, quotes skipped); else i + 1."""
    n = len(text)
    if text[i] == "\\":
        return min(i + 2, n)
    if text[i] == "'":
        j = text.find("'", i + 1)
        return n if j < 0 else j + 1
    if text.startswith("$'", i):
        j = i + 2
        while j < n and text[j] != "'":
            j += 2 if text[j] == "\\" else 1
        return min(j + 1, n)
    if text[i] == "`":
        j = i + 1
        while j < n and text[j] != "`":
            j += 2 if text[j] == "\\" else 1
        return min(j + 1, n)
    if text[i] == '"':  # (round 4: its substitutions nest, `"$(echo ")")"`, as bash reads them)
        j = i + 1
        while j < n and text[j] != '"':
            if text[j] == "`" or text.startswith(("$(", "${"), j):
                j = quoted_end(text, j)
            else:
                j += 2 if text[j] == "\\" else 1
        return min(j + 1, n)
    if text.startswith(("$(", "${"), i):
        opener, closer = text[i + 1], ")" if text[i + 1] == "(" else "}"
        depth, j = 1, i + 2
        while j < n and depth:
            c = text[j]
            if c in "\\'\"`" or text.startswith("$'", j):
                j = quoted_end(text, j)
                continue
            depth += (c == opener) - (c == closer)
            j += 1
        return j
    return i + 1


# HARN-049 round 4: a git option that takes the next word as its value, at the end of the text read so far (with the fd
# number or `{name}` of a redirection glued to what follows)
GIT_TAKES_END = re.compile(rf"(?:^|\s)-{GIT_TAKES}[ \t]*(?:[0-9]+|\{{\w+\}})?$")


def arith_closed(text: str, k: int, d: int) -> bool:
    """HARN-049 round 4: whether the arithmetic frame read at text[k], `d` plain parentheses open in it, ends with
    `))` (real arithmetic, as bash tries it first) rather than a lone `)` (a subshell); an unclosed one counts as
    arithmetic (bash runs none of it)."""
    n = len(text)
    while k < n:
        c = text[k]
        if c in "\\'\"`" or text.startswith(("$'", "$(", "${"), k):
            k = quoted_end(text, k)
            continue
        if c == "(":
            d += 1
        elif c == ")":
            if not d:
                return text.startswith("))", k)
            d -= 1
        k += 1
    return True


def heredoc_delimiter(word: str) -> str:
    """HARN-049 round 5: a heredoc's delimiter as bash takes it from its word, quotes removed and what they hold kept:
    `'E'"'"` is E', `"E\\\\"` is E\\, `"\\E"` is \\E, `$'\\x45'` is E (round 4 dropped every quote and backslash)."""
    out, i, n = [], 0, len(word)
    while i < n:
        c = word[i]
        if c == "\\":
            out.append("" if word[i + 1:i + 2] == "\n" else word[i + 1:i + 2])
            i += 2
        elif c == "'":
            j = word.find("'", i + 1)
            j = n if j < 0 else j
            out.append(word[i + 1:j])
            i = j + 1
        elif word.startswith("$'", i):
            j = quoted_end(word, i)
            out.append(ansi_c(word[i + 2:j - 1 if j > i + 2 and word[j - 1] == "'" else j]))
            i = j
        elif c == '"' or word.startswith('$"', i):
            i += 2 if c == "$" else 1
            while i < n and word[i] != '"':
                if word[i] == "\\" and word[i + 1:i + 2] in ('"', "\\", "$", "`", "\n"):
                    out.append("" if word[i + 1] == "\n" else word[i + 1])
                    i += 2
                else:
                    out.append(word[i])
                    i += 1
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


# HARN-049 round 9: the words bash reads as reserved where a command begins (`case` apart)
BASH_RESERVED = ("!", "{", "do", "then", "else", "elif", "if", "while", "until", "time", "coproc", "function")
# HARN-049 round 5: a heredoc's delimiter word, quotes and all (no here-string's)
HEREDOC_OP = re.compile(r"(?<!<)<<(?!<)")
HEREDOC_WORD = re.compile(r"""(?<!<)<<(?!<)-?[ \t]*((?:'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^\s;&|()<>'"\\])+)""")


def exact_differs(text: str) -> bool:
    """HARN-049 round 5: whether redirections_read's exact reading can differ from its other one: `$[`, a `((` and a `#`,
    a `)` after a `<<` on its line (a substitution's unterminated heredoc), or a delimiter whose quotes the other
    reading removes otherwise than bash or that holds what GIT_REDIRECT stops at (`$(…)`, a quoted blank), or a
    `<<-` apart from its word (GIT_REDIRECT reads `<<` and `-`), or an escaped backquote. (Linear: a line is searched once for its first heredoc.)"""
    return "$[" in text or ("((" in text and "#" in text) or "=~" in text or re.search(r"\w\[", text) is not None or ("=(" in text and "[" in text) or \
        re.search(r"<<-[ \t]", text) is not None or "\\`" in text or \
        any((m := HEREDOC_OP.search(line)) and ")" in line[m.end():] for line in text.split("\n") if "<<" in line) or \
        any(heredoc_delimiter(w) != re.sub(r"['\"\\]", "", w) or re.search(r"[^\w.\-'\"\\]", w)
            for w in HEREDOC_WORD.findall(text)) or \
        early_body_end(text)


def early_body_end(text: str) -> bool:
    """HARN-049 round 5: whether a line starts with a heredoc's delimiter and holds a parenthesis, where bash 5.2 ends a
    substitution's heredoc body early and runs the rest of the line (`x=$(cat <<E` … `E); …`). Linear in the lines: each
    is looked up once per delimiter length."""
    delims = {heredoc_delimiter(w) for w in HEREDOC_WORD.findall(text)} - {""}
    sizes = {len(d) for d in delims}
    return any(any(line.lstrip("\t")[:k] in delims for k in sizes)
               for line in text.split("\n") if "(" in line or ")" in line) if delims else False


def redirections_read(text: str, exact: bool | str = False, parts: list[str] | None = None,
                      dropped: list[bool] | None = None) -> str:
    """HARN-049: the text with each redirection taken out of the words as bash takes it out, for the readers that
    split words without knowing redirections: the operator, its fd number or `{name}`, and its target read as one
    shell word (quotes, escapes and expansions in it) are a blank (`rm>f -rf x` → `rm  -rf x`, `git -C 2>&1 . push`
    → `git -C  . push`), and a duplication's word that starts with `-` is the close, taken out, and the word after it
    (`>&---force` → ` --force`). A heredoc's operator and delimiter, a process substitution and
    the text inside quotes are kept, and the commands inside a substitution are read the same way. (Round 1: taken
    out, not written `_`, so a redirection between an option and its value hides neither.) Round 2: a heredoc's body
    and a comment are copied as written (a quote in them opened nothing for bash, but did here, and hid every later
    redirection), so are the operators inside `${…}`, and a target holding a substitution is also read on a line of
    its own at the end (`: <target>`), its commands judged. Round 3: a target across lines is taken out too, a
    heredoc's body starts at a newline of the frame it was opened in and only where its delimiter line comes, and
    arithmetic is read as commands (a `$((` bash reads as subshells is one). Round 5, `exact` (a reading of its own,
    added to the other): a substitution's unterminated heredoc takes its body from the lines after it (`x=$(cat <<E)`),
    a delimiter is the word bash makes of it (`<<'E'"'"` is E'), a `#` in real arithmetic is no comment (`(( a # it's
    ))` quotes on, as bash's matching does), and `$[…]` is read like `${…}`."""
    out: list[str] = []
    # "cmd" (commands: the top, `$(…)`, `<(…)`), "`" (backquoted commands), '"' (double quotes), "{" (a `${…}`),
    # "a" (arithmetic, `$((…))` and `((…))`)
    stack = ["cmd"]
    depth = [0]  # the plain `(` (or `{` in a "{" frame) open in each frame that a close closes first
    word = [""]  # the current word's text so far, per frame
    pending: list[tuple[str, bool, int]] = []  # heredocs whose bodies start at the next line: delimiter, tabs, frame
    targets: list[str] = []  # targets holding a substitution
    moved: list[str] = []  # (round 4) heredocs between a git option and its value, written at their line's end
    resolved: list[str] = []  # (round 4) backquoted commands with their escapes resolved, read at the end
    renamed: dict[str, str] = {}  # (round 5, exact) heredoc delimiters written as a plain word
    aopen: dict[int, int] = {}  # (round 5, exact) per arithmetic frame's level, where its inner `(` stands
    closes: list[dict[int, int]] = []  # (round 5, exact) each `(`'s matching `)`, quotes skipped, no comment read
    rx = [0]  # (round 6, exact) 1 after a `=~` word, 2 in the word after it (a `[[` regex)
    ctx: list[list[bool]] = []  # (round 7, exact) per frame: the next word in command position, in a compound
    # assignment `m=( … )`, in a `[[ … ]]`: bash reads `ident[…]` as a subscript only at a command's (or an
    # assignment's) position and a `[` at a word's start only in a compound assignment, a `=~` regex only in `[[`

    def word_end(w: str) -> None:  # (round 7, exact) what the word that ends leaves for the next one
        if w and exact == "bash":
            bash_word_end(w)
        elif w:
            if w == "[[" and ctx[-1][0]:
                ctx[-1][2] = True
            elif w == "]]":
                ctx[-1][2] = False
            name = ctx[-1][3] and re.fullmatch(r"[A-Za-z_]\w*", w) is not None  # (round 8) `coproc`'s NAME word
            ctx[-1][3] = (w == "coproc")  # (round 8) the next word may be `coproc NAME`, still a command's position
            ctx[-1][0] = ctx[-1][0] and (name or w in ("!", "{", "do", "then", "else", "elif", "if", "while", "until", "time", "coproc")
                                         or re.match(r"[A-Za-z_]\w*(?:\[.*)?\+?=", w, re.S) is not None)
    i, n = 0, len(text)

    def bash_word_end(w: str) -> None:
        """Round 9, the `bash` reading: where bash 5.2's lexer reads `name[` as a subscript (after a word at a command's
        position, an assignment, a redirection there, `coproc`'s NAME whatever word it is, `time -p`/`--`, `function`'s
        NAME), its states: "R" reserved words read, "N" after `coproc NAME` or `function NAME` (reserved words but
        `time` read, no redirection list), "A" after an assignment (an assignment or a subscript only), "L" a
        redirection list begun at "R" (likewise), False none; pending: "coproc", "time", "-p", "function", "case",
        "case2" (its word), "pat" (a case pattern: no command until its `)`)."""
        st, pend = ctx[-1][0], ctx[-1][3]
        # (round 10: after `]]`, `((…))`, `}`, `fi`, `done`, `esac` bash reads reserved words: `if [[ 1 ]] then m[`)
        closer = (w == "]]" and ctx[-1][2]) or w == "((x))" or (st in ("R", "N") and w in ("}", "fi", "done", "esac")) or \
            (pend == "pat" and w == "esac")
        if w == "[[" and st in ("R", "N"):
            ctx[-1][2] = True
        elif w == "]]":
            ctx[-1][2] = False
        new = False
        if pend == "pat":
            st, new = False, (False if w == "esac" else "pat")
        elif pend == "function":
            st = "N"
        elif pend == "case":
            st, new = False, "case2"
        elif pend == "case2":
            st, new = False, ("pat" if w == "in" else False)
        elif pend == "for":  # (round 10: `for NAME`, `select NAME`, `for ((…))`: a `do` or `{` right after is reserved)
            st, new = False, "for2"
        elif pend == "for2" and w in ("do", "{"):
            st = "R"
        elif st in ("R", "N") and w in ("for", "select"):
            st, new = False, "for"
        elif st and re.match(r"[A-Za-z_]\w*(?:\[.*)?\+?=", w, re.S):
            st = "A"
        elif st == "R" and pend == "coproc" and (w not in BASH_RESERVED or w == "time"):
            st = "N"  # (`coproc time …`: `time` is its NAME)
        elif st == "R" and ((pend == "time" and w in ("-p", "--")) or (pend == "-p" and w == "--")):
            new = "-p" if w == "-p" else False
        elif st in ("R", "N") and w in BASH_RESERVED + ("case",) and not (st == "N" and w == "time"):
            st = False if w in ("function", "case") else "R"
            new = w if w in ("coproc", "time", "function", "case") else False
        else:
            st = False
        if closer and not new:
            st = "R"
        ctx[-1][0], ctx[-1][3] = st, new

    def pop() -> None:  # (round 4: and the heredocs opened in the frame closed: no later line is their body)
        aopen.pop(len(stack), None)
        closed = stack.pop()
        depth.pop(), word.pop()
        # (round 5, exact: but a substitution's unterminated heredoc takes its body from the next line read, in any
        # frame, as bash 5 reads `x=$(cat <<E)` then the body: frame -1; arithmetic's own shift opens none)
        keep = exact and closed not in ("a", "[")
        if dropped is not None and closed not in ("a", "[") and any(p[2] > len(stack) for p in pending):
            dropped.append(True)  # (round 6: a heredoc left pending by its substitution's close, whose `)` may stand on a
            # later line than its `<<`, past a newline in quotes, backquotes, arithmetic or an inner substitution: the
            # exact reading is made for it, as exact_differs's own `)`-on-its-line test misses it)
        pending[:] = [p if p[2] <= len(stack) else (p[0], p[1], -1) for p in pending if keep or p[2] <= len(stack)]

    def real_arith() -> bool:
        """Round 5, exact: whether the arithmetic frame on top is real arithmetic: its inner `(` closes right before a
        `)`, as bash tries it first (no comment in it, quotes skipped); an unclosed one counts (bash runs none of it).
        In real arithmetic a `#` is no comment (`(( a # it's ))` quotes on to the next `'`); in a subshell it is."""
        if not closes:
            found, opened, k = {}, [], 0
            while k < n:
                ch = text[k]
                if ch in "\\'\"`" or text.startswith(("$'", "${"), k):
                    k = quoted_end(text, k)
                    continue
                if ch == "(":
                    opened.append(k)
                elif ch == ")" and opened:
                    found[opened.pop()] = k
                k += 1
            closes.append(found)
        end = closes[0].get(aopen.get(len(stack), -1))
        return end is None or text.startswith("))", end)

    def backquoted(i: int, dq: bool = False) -> tuple[str, int]:
        """Round 4: a backquoted command ends at the next unescaped backquote, whatever quote or comment comes
        before it (bash finds its end first, then reads it): its text read on its own, and where it ends. With its
        escapes resolved as bash resolves them first (a backslash before a backslash, a backquote or a `$`, and before
        `"` in double quotes), it is also read on a line of its own at the end, as the commands bash runs."""
        j = i + 1
        while j < n and text[j] != "`":
            j += 2 if text[j] == "\\" else 1
        j = min(j, n)
        raw = text[i + 1:j]
        if (inner := re.sub(r'\\([\\`$"])' if dq else r"\\([\\`$])", r"\1", raw)) != raw:
            resolved.append(redirections_read(inner, exact, None, dropped))
            if dropped is not None:  # (round 6: and for any escape bash resolves in backquotes, `\\` and `\$` (and
                dropped.append(True)  # `\"` in double quotes) as well as exact_differs's escaped backquote)
            if exact:  # (round 5: in place, the escapes kept would make the readers' quotes lose their place: its
                raw = ""  # commands are read at the end, resolved, and in place in the other reading)
        return "`" + redirections_read(raw, exact, None, dropped) + ("`" if j < n else ""), min(j + 1, n)

    while i < n:
        c, mode = text[i], stack[-1]
        if exact:
            del ctx[len(stack):]
            while len(ctx) < len(stack):
                ctx.append(["R" if exact == "bash" else True, False, False, False, False])
        if mode == '"':
            if c == "\\":
                out.append(text[i:i + 2])
                i += 2
            elif c == '"':
                pop()
                out.append(c)
                i += 1
            elif c == "`":
                read, i = backquoted(i, True)
                out.append(read)
            elif text.startswith(("$(", "${"), i):  # (round 4: a `${…}` too, its quotes nesting as bash reads them)
                stack.append("cmd" if text[i + 1] == "(" else "{"), depth.append(0), word.append("")
                out.append(text[i:i + 2])
                i += 2
            else:
                out.append(c)
                i += 1
            continue
        if c == "\\" or c == "'" or text.startswith("$'", i):
            j = quoted_end(text, i)
            out.append(text[i:j])
            word[-1] += text[i:j]
            i = j
            continue
        if c == '"':
            word[-1] += c
            stack.append('"'), depth.append(0), word.append("")
            out.append(c)
            i += 1
            continue
        if text.startswith("$((", i) or (text.startswith("((", i) and not word[-1] and mode in ("cmd", "`")):
            k = 3 if c == "$" else 2
            word[-1] += "((x))" if exact == "bash" and k == 2 else "x"  # (round 10: an arithmetic command, for the bash reading)
            stack.append("a"), depth.append(0), word.append("")
            aopen[len(stack)] = i + k - 1
            out.append(text[i:i + k])
            i += k
            continue
        if c == "`" and mode != "`":
            word[-1] += "x"
            read, i = backquoted(i)
            out.append(read)
            continue
        if exact and exact != "flat" and c == "[" and mode in ("cmd", "`") and not ctx[-1][2] and \
                ((ctx[-1][0] and re.fullmatch(r"[A-Za-z_]\w*", word[-1])) or (ctx[-1][1] and not word[-1])):
            word[-1] += c  # (round 6, exact: an assignment's subscript, `m[ # ' ]=1`: no comment or operator in it, as
            stack.append("["), depth.append(0), word.append("")  # bash reads it to its `]`)
            out.append(c)
            i += 1
            continue
        if text.startswith(("$(", "<(", ">(", "${"), i) or (exact and text.startswith("$[", i)) or \
                (c == "`" and mode != "`"):
            word[-1] += "x"  # (round 5, exact: and `$[…]`, old arithmetic: no comment, operator or heredoc in it either)
            k = 1 if c == "`" else 2
            stack.append({"`": "`", "$": {"{": "{", "[": "["}.get(text[i + 1], "cmd")}.get(c, "cmd"))
            depth.append(0), word.append("")
            out.append(text[i:i + k])
            i += k
            continue
        if exact and rx[0] and ctx[-1][2] and c == "(" and mode in ("cmd", "`"):
            rx[0] = 2  # (round 6, exact: a `[[ … =~ … ]]` regex's group, `( #' )`: no comment or operator in it, as
            word[-1] += c  # bash reads it to its `)`)
            stack.append("r"), depth.append(0), word.append("")
            out.append(c)
            i += 1
            continue
        if mode == "a" and c in "()":
            if c == "(":
                depth[-1] += 1
            elif depth[-1]:
                depth[-1] -= 1
            elif text.startswith("))", i):
                pop()
                out.append("))")
                i += 2
                continue
            else:  # (round 3: `$((cd .) && …)`: no arithmetic, a subshell in a substitution, as bash reads it)
                stack[-1] = "cmd"
                if exact:
                    ctx[-1][0] = "R" if exact == "bash" else True
            word[-1] = ""
            out.append(c)
            i += 1
            continue
        if (mode == "{" and c in "{}") or (mode == "[" and c in "[]") or (mode == "r" and c in "()"):
            if c in "{[(":
                depth[-1] += 1
            elif depth[-1]:
                depth[-1] -= 1
            else:
                pop()
            out.append(c)
            i += 1
            continue
        if (c == "`" and mode == "`") or (c == ")" and len(stack) > 1 and mode == "cmd" and not depth[-1]):
            pop()
            out.append(c)
            i += 1
            continue
        if mode in ("{", "[", "r"):  # inside `${…}`, `<` and `>` and a `#` are no operators (round 3: arithmetic is read as
            # commands, as a `$((` bash reads as subshells would be; an operator taken out of real arithmetic is harmless)
            word[-1] += c
            out.append(c)
            i += 1
            continue
        if c == "#" and not word[-1] and not (exact and mode == "a" and real_arith()):  # a comment, to its line's end
            j = text.find("\n", i)  # (round 2; round 5, exact: in real arithmetic none, and in a subshell to the end)
            j = n if j < 0 else j
            if mode == "a" and not exact and (k := text.find("))", i, j)) >= 0:
                j = k  # (round 4: in arithmetic, no further than a `))` on its line: `(( 1 #)); rm>f …`)
            out.append(text[i:j])
            i = j
            continue
        if c in "<>" or text.startswith("&>", i):
            op = next(o for o in REDIRECT_OPS if text.startswith(o, i))
            w, start = word[-1], i
            fd = bool(w) and re.fullmatch(r"[0-9]+|\{\w+\}", w) is not None
            if exact and not fd:
                word_end(w)
            if exact == "bash":  # (round 9: a redirection list only where reserved words are read: `x=1 >f m[` is none)
                ctx[-1][0] = "L" if ctx[-1][0] in ("R", "L") else False
                ctx[-1][3] = False
            i += len(op)
            word[-1] = ""
            if op in ("<<", "<<-"):  # a heredoc: its operator and delimiter kept, its body copied as written
                j = i
                while j < n and text[j] in " \t":
                    j += 1
                k = j
                while k < n and text[k] not in " \t\n;&|()<>":
                    k = quoted_end(text, k)
                if k > j:  # (round 4: no delimiter, no heredoc: `(( x <<` then a newline is arithmetic)
                    pending.append((heredoc_delimiter(text[j:k]) if exact else re.sub(r"['\"\\]", "", text[j:k]),
                                    op == "<<-", len(stack)))
                before, b = "", len(out)
                while b and len(before) < 40:
                    b -= 1
                    before = out[b][-40:] + before
                written = text[start:k]
                if exact and k > j:  # (round 5: the operator glued to its word, a word GIT_REDIRECT reads: `git <<- E
                    d = text[j:k]  # push`, `git <<$(x) push`, `<<'a b'`, as `<<-E`, `<<__x_`, `<<'a_b'`, and its
                    if re.search(r"[^\w.\-'\"\\]", d):  # delimiter line so)
                        renamed[heredoc_delimiter(d)] = d = re.sub(r"[^\w.-]", "_", heredoc_delimiter(d)) or "_"
                        d = f"'{d}'" if re.search(r"['\"\\]", text[j:k]) else d
                    written = text[start:start + len(op)] + d
                if GIT_TAKES_END.search(before):  # (round 4: `git -C <<E . push -f`: the value is the word after it)
                    if fd:
                        del out[len(out) - len(w):]
                    out.append(" ")
                    moved.append(written)
                    i = k
                    continue
                out.append(("" if fd or not w else " ") + written)
                i = k
                continue
            j = i
            while j < n and text[j] in " \t":
                j += 1
            if op.endswith("&") and j < n and text[j] == "-":
                j += 1  # a close: the rest of its word is a word of its own
            else:
                k = j
                # (round 1: a backquoted command's closing backquote ends the target, as bash ends it there)
                while k < n and text[k] not in " \t\n;&|()<>" and not (text[k] == "`" and mode == "`"):
                    k = quoted_end(text, k)
                if any(x in text[j:k] for x in ("$(", "`", "<(", ">(")):
                    targets.append(text[j:k])  # (round 2: its commands run as bash expands the name)
                j = k
            if fd:  # the fd number or `{name}` is the redirection's: taken out of the words with it
                del out[len(out) - len(w):]
            out.append(" ")  # (round 3: a target across lines too: one word to bash, whatever it holds)
            i = j
            continue
        if c == "\n" and pending and pending[0][2] == len(stack) and mode == "a" and \
                (real_arith() if exact else arith_closed(text, i, depth[-1])):  # (round 5, exact: once per frame)
            pending[:] = [p for p in pending if p[2] < len(stack)]  # (round 4: a shift in real arithmetic, no heredoc)
        if c == "\n" and pending and pending[0][2] in (len(stack), -1):
            # the heredocs' bodies, each to its delimiter line, copied as written (round 2); round 3: only at a newline
            # of the frame the heredoc was opened in (bash reads a substitution's lines first), and only where its
            # delimiter line comes: otherwise the rest is read on as commands (`$[1<<2]`, a body ended by `E)`)
            if moved:
                out.append(" " + " ".join(moved))
                moved.clear()
            out.append(c)
            i += 1
            for delim, tabs, frame in pending:
                end, j, cut = None, i, None
                while j < n:
                    k = text.find("\n", j)
                    k = n if k < 0 else k + 1
                    line = text[j:k].rstrip("\n")
                    if (line.lstrip("\t") if tabs else line) == delim:
                        end = k
                        break
                    if exact and frame != 1 and delim and \
                            (line.lstrip("\t") if tabs else line).startswith(delim) and ("(" in line or ")" in line):
                        cut = j + len(line) - len(line.lstrip("\t") if tabs else line) + len(delim)
                        break
                    j = k
                if cut is not None:
                    # (round 5, exact: bash 5.2 ends a substitution's heredoc at a line that starts with its delimiter
                    # and holds a parenthesis, before any delimiter line, and runs the rest of that line)
                    out.append(text[i:cut] + "\n")
                    i = cut
                    break
                if end is None:
                    break
                if delim in renamed:  # (round 5, exact: as its operator's word is written)
                    t = len(line) - len(line.lstrip("\t")) if tabs else 0
                    out.append(text[i:j + t] + renamed[delim] + text[j + len(line):end])
                else:
                    out.append(text[i:end])
                i = end
            pending.clear()
            if exact and mode in ("cmd", "`"):
                word_end(word[-1])
                ctx[-1][0] = "R" if exact == "bash" else True
                if exact == "bash" and ctx[-1][3] != "pat":
                    ctx[-1][3] = False
            word[-1] = ""
            continue
        if exact and mode in ("cmd", "`"):
            rx[0] = 1 if c in " \t" and (word[-1] == "=~" or rx[0] == 1) else 2 if rx[0] and c not in " \t\n;&()" else 0
            if not ctx[-1][2]:
                rx[0] = 0  # (round 7: a regex only in `[[ … ]]`, where a `|` is in its word: `=~ a|( #' )`)
        if exact == "bash" and mode in ("cmd", "`") and c in " \t\n;&|()" and not (c == "|" and rx[0] == 2):
            if c == "(" and re.fullmatch(r"[A-Za-z_]\w*(?:\[.*\])?\+?=", word[-1], re.S):
                ctx[-1][1], ctx[-1][4] = True, ("A" if ctx[-1][0] else False)  # (round 9: what it leaves after it)
                ctx[-1][0], word[-1] = False, ""  # (no `name[` subscript inside it, a `[` at a word's start only)
            elif c == ")" and ctx[-1][1]:
                word_end(word[-1])
                ctx[-1][0], ctx[-1][1] = ctx[-1][4], False
            else:
                word_end(word[-1])
                if ctx[-1][3] == "pat":  # a case pattern: its `)` begins the arm's commands
                    if c == ")":
                        ctx[-1][0], ctx[-1][3] = "R", False
                elif c == ";" and text.startswith((";;", ";&"), i):
                    ctx[-1][0], ctx[-1][3] = False, "pat"  # (`;;`, `;&`, `;;&`: a pattern comes next)
                elif c not in " \t":
                    ctx[-1][0], ctx[-1][3] = "R", False
        elif exact and mode in ("cmd", "`") and c in " \t\n;&|()" and not (c == "|" and rx[0] == 2):
            if c == "(" and re.fullmatch(r"[A-Za-z_]\w*(?:\[.*\])?\+?=", word[-1], re.S):
                ctx[-1][1] = True  # (round 7: a compound assignment, `declare -A m=([ # ' ]=1 …)`)
                word[-1] = ""
            else:
                word_end(word[-1])
                if c not in " \t":
                    ctx[-1][0] = True
                    ctx[-1][3] = False  # (round 8) a new command begins: no `coproc` NAME pending
                if c == ")" and ctx[-1][1]:
                    ctx[-1][1] = False
        if c in " \t\n;&|()" and not (exact and c == "|" and rx[0] == 2 and mode in ("cmd", "`")):
            if mode == "cmd" and len(stack) > 1:
                depth[-1] += (c == "(") - (c == ")" and depth[-1] > 0)
            word[-1] = ""
        else:
            word[-1] += c
        out.append(c)
        i += 1
    if parts is not None:  # (round 5, exact: the backquoted commands' resolved readings apart, so that a quote in
        parts += resolved  # one pairs with none before it: `echo `echo \\\`'`; echo $'\''` then a line)
        resolved.clear()
    return "".join(out) + "".join(" " + m for m in moved) + "".join("\n: " + redirections_read(t, exact, None, dropped) for t in targets) + \
        "".join("\n" + r for r in resolved)


def redirection_readings(text: str, parts: list[str]) -> list[str]:
    """HARN-049 round 6: redirections_read's readings of a text: the other one, and the exact one where exact_differs
    says it can differ, or the other one dropped a heredoc its substitution's close left pending (`x=$(cat <<E; echo "`
    then `")` and the body: bash reads the body from the next line) or resolved a backslash in backquotes."""
    dropped: list[bool] = []
    out = [redirections_read(text, False, None, dropped)]
    if dropped or exact_differs(text):
        out.append(redirections_read(text, True, parts))
        if "[" in text:  # (round 9: and with bash's own command positions, and with no subscript read)
            out += [redirections_read(text, "bash", parts), redirections_read(text, "flat", parts)]
    return out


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
    k = next((k for k, w in enumerate(raw) if Path(OPENERS.sub("", w)).name in ENV_RUNNERS), len(raw))
    return runner_assignments(raw, k, k < len(raw) and Path(OPENERS.sub("", raw[k])).name == "env")


def runner_assignments(raw: list[str], j: int, env: bool, depth: int = 0) -> list[tuple[str, str, str]]:
    """env_arguments from raw[j], the runner's word, on (HARN-052 R6: env's -S/--split-string read as more of its own
    words, glued, `=` or apart, to a bounded depth: `env -S'HOME=h' git status`, `env --split-string='A=1 HOME=h' …`)."""
    found = []
    while (j := j + 1) < len(raw) and (raw[j].startswith("-") or "=" in raw[j]):
        if m := ASSIGNMENT.fullmatch(raw[j]):
            found.append(m.groups())
        elif env and (split := env_split_string(raw, j)) is not None:
            string, j = split
            # (HARN-052 R7: env's -S turns `\_` and its other whitespace escapes into separators, so `-S'\_HOME=h'`
            # sets HOME; shlex keeps them glued (`_HOME=h`) and would miss it, so unescape them to a blank first)
            string = re.sub(r"\\[ _tnrfv]", " ", string)
            try:
                more = shlex.split(string, posix=True)
            except ValueError:
                more = string.split()
            found += runner_assignments(["env"] + more, 0, True, depth + 1) if depth < 2 else [("HOME", "", None)]
        elif raw[j] in ENV_TAKES:
            j += 1
    return found


def declared_assignments(segment: str) -> list[tuple[str, str, str]]:
    """HARN-052 R8: the NAME=value arguments of export, declare, typeset, local or readonly as the builtin reads them,
    after quote removal: `export "HOME=h"`, `declare -x 'HOME'=h`, `export H"OME"=h` set HOME as `export HOME=h` does
    (a prefix assignment's quoted NAME= is a command's name, but a declarer's argument is assigned all the same)."""
    try:
        raw = [OPENERS.sub("", w) for w in shlex.split(segment, posix=True)]
    except ValueError:
        return []
    d = next((n for n, w in enumerate(raw) if w in DECLARERS), None)
    return [] if d is None else [m.groups() for w in raw[d + 1:] if (m := ASSIGNMENT.fullmatch(w))]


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


def env_problem(cmd: str, ansi: bool = True) -> str | None:
    """HARN-032: a git command that runs the project's hooks, run with a config file git reads set through the
    environment (GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM, GIT_CONFIG, a HOME or XDG_CONFIG_HOME) or with another place
    to find its hooks' programs (PATH other than appended to with absolute entries, `unset PATH`, Python's, the dynamic
    loader's or bash's settings, GIT_EXEC_PATH). A NAME=value word anywhere in a segment counts for that segment (a
    prefix, after env, nice or sudo, in a case branch, a process substitution); one that outlives its segment (alone in
    it after reserved words, a brace group, eval, builtin or command; after export or declare; a for or select loop's
    variable; anything once `set -a` ran) counts for every later segment too, and on a line that defines a function
    any setting counts. A
    word whose NAME= is quoted (a message) is no assignment; a heredoc's body is text unless a shell reads it; a script
    a shell runs is checked as its own command. Each segment is read once: linear in the command. Round 14: the
    heredocs are read three ways (the lexer's, the lexer's without round 13's seal, main's lines): any refusal counts."""
    texts = [without_heredoc_bodies(cmd)]
    if "<<" in cmd:
        texts += [without_heredoc_bodies(cmd, False), line_heredoc_join(cmd)]
        # Round 15: and with every body dropped (a shell's still joined), as heredoc_span ends them, at the delimiter
        # line only, and at a line that begins with it: a quote in a body kept, or in lines read as commands, can't
        # hide a setting on the lines outside them.
        texts += [without_heredoc_bodies(cmd, seal, True, mode) for seal, mode in ((True, 0), (False, 1), (False, 2))]
        if "eval" in cmd or "source" in cmd:
            # Round 17: and each without round 16's copy in place of a body source or eval reads: a quote the copy
            # closes (`# it's` in the body) hid the rest of the body and the lines after it (any refusal counts).
            texts += [without_heredoc_bodies(cmd, in_place=False), without_heredoc_bodies(cmd, False, in_place=False)]
            texts += [without_heredoc_bodies(cmd, seal, True, mode, False)
                      for seal, mode in ((True, 0), (False, 1), (False, 2))]
        if "eval" in (bare := re.sub(r"[\"'\\]", "", cmd)) or "source" in bare or \
                re.search(r"(?<![^\s;&|(){}])\.\s", bare):  # round 19: quotes and backslashes taken out (`"." f`)
            # Round 18: and with such a body as the lines it runs, in place, its own heredocs' bodies dropped.
            texts += [without_heredoc_bodies(cmd, seal, True, mode, 2) for seal, mode in ((True, 0), (False, 1))]
            if "$(" in cmd or "`" in cmd or "$'" in cmd:  # round 20: and with the line's substitutions blanked
                texts += [without_heredoc_bodies(cmd, seal, True, mode, 3) for seal, mode in ((True, 0), (False, 1))]
                # HARN-046: and the start line itself emitted so as well (in_place 4)
                texts += [without_heredoc_bodies(cmd, seal, True, mode, 4) for seal, mode in ((True, 0), (False, 1))]
    for text in dict.fromkeys(texts):
        if why := env_text_problem(text):
            return why
    # Round 18: and once more with each `$'…'` read as one quoted word, as bash does (`$'\''` holds a quote: read as
    # `$'\'` and `'`, it opened one that hid a sourced body's export and the lines after it); any refusal counts.
    if ansi and "$'" in cmd and (plain := ansi_words(cmd)) != cmd:
        return env_problem(plain, False)
    return None


def ansi_words(cmd: str) -> str:
    """Round 18's reading with each `$'…'` as one quoted word (`''`); a heredoc's `<<$'EOF'` delimiter stays as it is.
    Round 19: a `$'…'` that holds a heredoc's `<<` or runs past the end of its piece (a body, or the text between
    bodies, across a delimiter line) stays too: no such word does in bash (a `$'` in single quotes, `grep -v '^$'`, or
    in a message, "the $'s"), and read as one it took a `<<` or a delimiter line away, so a message's lines were read
    as commands; the `$'` words after its `$'` are still read (`echo 'cost 5$'` before a sourced body's `$'\''`)."""
    pieces = heredoc_pieces(cmd)
    ops = sorted(op for _, op in pieces if op >= 0)
    starts, ends, cur = [], [], 0
    for text, _ in pieces:  # the pieces are the command in order, less its delimiter lines
        k = cmd.find(text, cur)
        if k < 0:
            break
        starts.append(k)
        ends.append(cur := k + len(text))
    out, done, i = [], 0, cmd.find("$'")
    while i >= 0:
        m = ANSI_WORD.match(cmd, i)
        e = m.end() if m else i
        if m and not HEREDOC_OPERATOR_END.search(cmd, 0, i) and \
                not ((j := bisect.bisect_left(ops, i)) < len(ops) and ops[j] < e) and \
                (j := bisect.bisect_right(starts, i) - 1) >= 0 and e <= ends[j]:
            out += [cmd[done:i], "''"]
            done = e
            i = cmd.find("$'", e)
        else:
            i = cmd.find("$'", i + 1)
    return "".join(out) + cmd[done:]


ANSI_WORD = re.compile(r"\$'(?:[^'\\]|\\.)*'", re.S)
HEREDOC_OPERATOR_END = re.compile(r"<<-?[^\S\n]*\Z")  # `<<$'EOF'`: a delimiter, not a word


def env_text_problem(cmd: str) -> str | None:
    """env_problem's reading of one text, its heredoc bodies already dropped or joined."""
    parts = segments(cmd)
    hooked = [runs_hooked_git(seg) for seg in parts]
    later = [False] * (len(parts) + 1)
    for i in range(len(parts) - 1, -1, -1):
        later[i] = later[i + 1] or hooked[i]
    # HARN-052 S1: a config file the environment names, on a line that may run any git (git_could_run), not only one
    # that runs the hooks: git reads it on every command, and a key in it may run a program
    # (HARN-052 R7: and with env's -S whitespace escapes blanked, so `env -S'\_HOME=h'` — where `\_` is a separator —
    # names HOME here too; the found-assignment loop below is what actually refuses, so this only widens the pre-filter)
    flat = re.sub(r"['\"\\]", "", cmd)
    # (HARN-052 R8: and with quotes taken out, `export H"OME"=h`)
    files = bool(CONFIG_FILE_NAMED.search(cmd)) or \
        ("\\" in cmd and bool(CONFIG_FILE_NAMED.search(re.sub(r"\\[ _tnrfv]", " ", cmd)))) or \
        (flat != cmd and bool(CONFIG_FILE_NAMED.search(flat)))
    if (CONFIG_FILE_SET.search(flat) or read_sets_config(flat)) and git_could_run(cmd):
        return CONFIG_FILE_ANY_WHY  # (R3: set by a default, printf -v, read or mapfile, whose value isn't read)
    could = [files and git_could_run(seg) for seg in parts]
    later_could = [False] * (len(parts) + 1)
    for i in range(len(parts) - 1, -1, -1):
        later_could[i] = later_could[i + 1] or could[i]
    if not later[0] and not later_could[0]:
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
        if words[:1] and words[0] in DECLARERS:
            found += declared_assignments(segment)
        lasting = allexport or (bool(words) and (words[0] in DECLARERS or no_command(words)))
        if words[:1] == ["let"] or re.match(r"\s*(?:(?:then|do|else|!|\{)\s+)*\(\(", segment):
            found += [(n, "", None) for n in re.findall(r"[A-Za-z_]\w*", segment)]  # arithmetic: any value
            lasting = True
        if words[:1] in (["for"], ["select"]) and len(words) > 1 and re.fullmatch(r"[A-Za-z_]\w*", words[1]):
            found.append((words[1], "", None))
            lasting = True
        if words[:1] == ["unset"] and any(w.upper() == "PATH" for w in words[1:]):
            found.append(("PATH", "", None))
            lasting = True
        for name, op, value in found:
            if (why := risky_assignment(name, op, value)) and (hooked[i] or defines or (lasting and later[i + 1])):
                return why
            if name.upper() in CONFIG_FILE_VARS and (could[i] or defines or (lasting and later_could[i + 1])) and \
                    config_file_unsafe(name.upper(), op, value, cmd):
                return CONFIG_FILE_ANY_WHY
    return None


# HARN-052 S1: a word that may set one of CONFIG_FILE_VARS (an assignment, export, env, a loop's variable): not a
# reference (`$HOME`, `${HOME}`)
CONFIG_FILE_NAMED = re.compile(r"(?i)(?<![\w$])(?<!\$\{)(?:GIT_CONFIG(?:_GLOBAL|_SYSTEM)?|HOME|XDG_CONFIG_HOME)(?!\w)")
CONFIG_FILE_SET = re.compile(
    r"(?i)\$\{(?:GIT_CONFIG(?:_GLOBAL|_SYSTEM)?|HOME|XDG_CONFIG_HOME)(?:\[[^\]]*\])?:?=|"
    r"(?:(?<![\w-])(?:printf\s+(?:-\S+\s+)*-v\s*|getopts\s+\S+\s+|"
    r"declare\s+-\w*n\w*\s+\w+=|typeset\s+-\w*n\w*\s+\w+=|local\s+-\w*n\w*\s+\w+=))"
    r"(?<![\w$])(?:GIT_CONFIG(?:_GLOBAL|_SYSTEM)?|HOME|XDG_CONFIG_HOME)(?!\w)")
# R5: read, mapfile and readarray where a command starts (read_sets_config), not a word of a commit message
READ_WORD = re.compile(r"(?<![\w-])(?:read|mapfile|readarray)\b")
READ_REST = re.compile(r"[^;&|\n]*")
CONFIG_VAR_WORD = re.compile(r"(?i)(?<![\w$])(?:GIT_CONFIG(?:_GLOBAL|_SYSTEM)?|HOME|XDG_CONFIG_HOME)(?!\w)")
READ_STARTS = {"do", "then", "else", "elif", "if", "while", "until", "time", "builtin", "command", "exec", "eval", "-c"}


def read_sets_config(flat: str) -> bool:
    """R5: a read, mapfile or readarray where a command starts (after a separator, a keyword, a prefix builtin, `-c`,
    and any assignments), naming one of CONFIG_FILE_VARS later in its command: `read HOME`, `X=1 read -r HOME`, not
    `git commit -m 'Read HOME from env'`. Walked back by index, over the assignments only, so it stays linear."""
    for m in READ_WORD.finditer(flat):
        j = m.start()
        while True:
            i = j
            while i > 0 and flat[i - 1] in " \t":
                i -= 1
            if i == 0 or flat[i - 1] in ";&|({!\n`":
                break
            k = i
            while k > 0 and flat[k - 1] not in " \t\n;&|({!`":
                k -= 1
            word = flat[k:i]
            if word in READ_STARTS:
                break
            # (R6: and an option of the prefix before it, `time -p read HOME`, `command -p read HOME`)
            if re.fullmatch(r"[A-Za-z_]\w*=\S*", word) or word.startswith("-"):
                j = k
                continue
            j = -1
            break
        if j >= 0 and CONFIG_VAR_WORD.search(READ_REST.match(flat, m.end()).group()):
            return True
    return False
CONFIG_FILE_ANY_WHY = ("QA-4: a git command here reads its config from a file the environment names (GIT_CONFIG_GLOBAL, "
                       "GIT_CONFIG_SYSTEM, GIT_CONFIG, HOME, XDG_CONFIG_HOME) that the project, its git dir or this line "
                       "may have written, or that the guard can't read, and a key in it may run any program: name "
                       "/dev/null, or a file outside the project that this line doesn't write, spelled out")
MKTEMP_VALUE = re.compile(r"(?:^|[\s;&|(])(?:GIT_CONFIG(?:_GLOBAL|_SYSTEM)?|HOME|XDG_CONFIG_HOME)="
                          r"\"?\$\(mktemp(?: -d)?\)\"?(?=$|[\s;&|)])")
QUIET_REDIRECT = re.compile(r"(?:[0-9]*|&)>>?[ \t]*/dev/null|[0-9]*>&[0-9-]")


def line_writes(line: str) -> bool:
    """HARN-052 R1: a line that may write a file: a redirection to anything but /dev/null or a descriptor, or a program
    WRITE_CMD names (tee, cp, mv, install, sed -i, ln …)."""
    return bool(WRITE_CMD.search(QUIET_REDIRECT.sub(" ", line)))


def inside(path: str, base: str) -> bool:
    """HARN-052: a path (real) is the base or under it."""
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


@functools.lru_cache(maxsize=1)
def git_dirs() -> tuple[str, ...]:
    """HARN-052: the project's git dir and common dir, real paths, read without running git (the PreToolUse gate runs
    none, ESC-296): .git, or the directory a `.git` file names (`gitdir: …`) and the one its commondir names."""
    dot = ROOT / ".git"
    found = [dot]
    try:
        if dot.is_file():
            m = re.match(rb"gitdir:\s*(.+?)\s*$", read_data(dot))
            if m:
                found.append(ROOT / os.fsdecode(m.group(1)))
                try:
                    common = read_data(found[-1] / "commondir").strip()
                    found.append(found[-1] / os.fsdecode(common))
                except (OSError, GuardLimit):
                    pass
    except (OSError, GuardLimit):
        pass
    return tuple(dict.fromkeys(os.path.realpath(d) for d in found))


def in_project(path: str) -> bool:
    """HARN-052: a path, its symlinks resolved, is in the project or its git dir."""
    real = os.path.realpath(path)
    return inside(real, os.path.realpath(ROOT)) or any(inside(real, d) for d in git_dirs())


def config_file_unsafe(name: str, op: str, value: str | None, line: str) -> bool:
    """HARN-052 S1: a config file named by GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM or GIT_CONFIG (or the file git reads
    under HOME or XDG_CONFIG_HOME) that may hold what the guard never read: anything but /dev/null (the first three)
    or a plain absolute path (`~/` read as the home) whose files are outside the project and its git dir, real paths,
    on a line that names neither its last part nor the variable again (nor `.gitconfig` or `.config`). A loop's or arithmetic's value (None), an append, a relative path, a
    substitution, a variable or a glob is unsafe."""
    if value is None or op:
        return True
    if name in NO_CONFIG_OK and value == os.devnull:
        return False
    top = (_CALL_MEMO[0] or {}).get(("top",)) or line
    if value.startswith("$(mktemp") and MKTEMP_VALUE.search(line) and "TMPDIR" not in top and not line_writes(top) \
            and not re.search(rf"\$\{{?{name}\b", top):  # (R2: and nothing on the line writes into it)
        return False  # (R1: a fresh empty file or directory, `HOME=$(mktemp -d) git status`)
    if not value or re.search(r"[$`*?\[{\\\x00]", value) or value.startswith("~") and not re.match(r"~(?:/|$)", value):
        return True
    path = os.path.expanduser(value)
    if not os.path.isabs(path):
        return True
    files = [path] if name in NO_CONFIG_OK else \
        [os.path.join(path, ".gitconfig"), os.path.join(path, ".config", "git", "config")] if name == "HOME" else \
        [os.path.join(path, "git", "config")]
    if any(in_project(f) for f in files):
        return True
    # (the hook's own command, which holds a script's line too; this assignment taken out once, so another names it)
    flat = re.sub(r"['\"\\]", "", top).replace(f"{name}={value}", " ", 1)
    words = set(re.findall(r"[\w.-]+", flat))
    # (R1: the last part of each file git reads and of the value as written, `..` resolved; and any write on the line,
    # a redirection to a file or a writing program, since a name the shell builds, `/tmp/ab$'c'`, hides the last part)
    lasts = {Path(os.path.normpath(path)).name} | ({Path(os.path.normpath(path)).name} if name in NO_CONFIG_OK else set())
    # (R2: not `config`, the last part of the file under HOME or XDG_CONFIG_HOME: `HOME=/tmp/h git config …` names
    # git's subcommand; a write of the file is read by line_writes)
    return bool((lasts | {name, ".gitconfig", ".config"}) & words) or line_writes(top)


# HARN-041: git told to use another git directory, work tree or index. The project's hooks run by a path relative to the
# work tree's root, and the guard reads the repository's own index: a hook-running or history-writing git pointed
# elsewhere runs other hooks, or commits what the guard never read.
LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES")
LOCATION_KEYS = {"core.worktree", "core.bare", "core.hookspath"}
# Subcommands that run no hook of the project's and write no commit: these may take another location. Any other one,
# an alias, git-<name>, or a subcommand built by the shell may not.
LOCATION_SAFE = {"status", "log", "diff", "show", "rev-parse", "ls-files", "ls-tree", "ls-remote", "cat-file", "grep",
                 "blame", "annotate", "describe", "shortlog", "rev-list", "for-each-ref", "show-ref", "show-branch",
                 "name-rev", "diff-tree", "diff-files", "diff-index", "merge-base", "count-objects", "version", "help",
                 "var", "check-ignore", "check-attr", "check-ref-format", "whatchanged", "cherry", "range-diff",
                 "verify-commit", "verify-tag", "fsck", "archive", "reflog", "add", "rm", "mv", "restore", "checkout",
                 "switch", "reset", "branch", "fetch", "config", "remote", "clean", "gc"}  # round 5: not init or clone
LOCATION_TEXT = re.compile(r"(?i)--git-dir|--separate-git-dir|--work-tree|--bare\b|core\.(?:worktree|bare|hookspath)|"
                           r"GIT_(?:DIR|WORK_TREE|COMMON_DIR|INDEX_FILE|OBJECT_DIRECTORY|ALTERNATE_OBJECT_DIRECTORIES)"
                           r"(?!\w)|GIT_\w*\{")
LOCATION_SETTERS = {"export", "declare", "typeset", "readonly", "local", "read", "mapfile", "readarray", "printf",
                    "for", "select", "getopts", "env", "let", "eval"}
_NAMES = "|".join(LOCATION_VARS)
LOCATION_ASSIGN = re.compile(rf"(?i)(?<![\w$])(?:{_NAMES})(?:\[[^\]]*\])?(?::?=|\+=)")
LOCATION_NAME = re.compile(rf"(?i)(?<![\w$])(?:{_NAMES})(?!\w)")
LOCATION_BRACE = re.compile(r"(?i)(?<![\w$])GIT_\w*\{")
SETTLED = {"echo", "printf", "cd", "pwd", "export", "declare", "typeset", "local", "readonly", "unset", "set", "true",
           "false", "test", "[", "[[", ":", "read", "exit", "return", "ls", "cat", "mkdir", "shift", "wait", "sleep"}
LOCATION_OPTION_WHY = ("QA-2: a git command that runs the project's hooks or writes history may not be pointed at another "
                       "git directory, work tree or index (--git-dir, --work-tree, --bare, -c core.worktree, core.bare "
                       "or core.hooksPath): its hooks would resolve elsewhere, or it would commit what the guard didn't "
                       "read. Run it in the repository itself (cd there, or git -C <dir>), or ask the person")
LOCATION_ENV_WHY = ("QA-2: this command sets git's location environment (GIT_DIR, GIT_WORK_TREE, GIT_COMMON_DIR, "
                    "GIT_INDEX_FILE, GIT_OBJECT_DIRECTORY, GIT_ALTERNATE_OBJECT_DIRECTORIES) and runs a git command that "
                    "runs the project's hooks or writes history, or a program that could: git would run other hooks, or "
                    "commit what the guard didn't read. Run it without those variables (cd into the repository, or git "
                    "-C <dir>), or ask the person. A commit message that names one goes in a file (-F file)")
LOCATION_BUILT_WHY = ("QA-2: on a line that names another git directory, work tree or index, a git subcommand, option or "
                      "program the shell builds ($…, `…`, a glob) can't be checked (HARN-041); spell it out")


@functools.lru_cache(maxsize=1 << 14)
def is_git_name(word: str) -> bool:
    return Path(re.split(r"[&|;(!{]", OPENERS.sub("", word))[-1]).name == "git"


def git_call(words: list[str], k: int, loose: bool = True) -> tuple[bool, str | None, bool]:
    """(moved, subcommand, built) for the git at words[k]: moved when one of its own options, before the subcommand,
    points it at another git directory, work tree or index (`--git-dir` naming `.git`, and `--work-tree` naming `.`
    next to it, are the repository found from here, as git finds it without them); built when an option or the
    subcommand slot holds an expansion, a backtick or a glob (an option's only where the segment has one outside
    quotes, `loose`: a quoted expansion is one word, and can't add a subcommand)."""
    moved = built = False
    git_dir_here = work_tree_here = None
    i = k + 1
    while i < len(words) and (words[i].startswith("-") and words[i] != "--" or REDIRECTION.match(words[i])):
        opt = words[i]
        if m := REDIRECTION.match(opt):  # round 1: `git 2>/dev/null --git-dir=… commit`
            i += 2 if m.end() == len(opt) else 1
            continue
        if loose and re.search(r"[$`*?\[{]", opt):
            built = True
        name, eq, value = opt.partition("=")
        takes = name in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source",
                         "--shallow-file") and not eq
        if takes:
            value = words[i + 1] if i + 1 < len(words) else ""
            if loose and re.search(r"[$`*?\[{]", value):
                built = True
        if name == "--git-dir":
            git_dir_here = (git_dir_here is not False) and value.rstrip("/") in (".git", "./.git")
        elif name == "--work-tree":
            work_tree_here = (work_tree_here is not False) and value.rstrip("/") in (".", "") and value != ""
        elif name == "--bare":
            moved = True
        elif name in ("-c", "--config-env"):
            if value.partition("=")[0].lower() in LOCATION_KEYS:
                moved = True
        elif opt.startswith("-c") and opt[2:].partition("=")[0].lower() in LOCATION_KEYS:
            moved = True
        i += 2 if takes else 1
    if git_dir_here is False or work_tree_here is False or (work_tree_here and not git_dir_here):
        moved = True
    sub = words[i] if i < len(words) else None
    if sub is not None and re.search(r"[$`*?\[{]", sub):
        built = True
    return moved, sub, built


def git_sub_index(words: list[str], k: int) -> int:
    """HARN-052 R4: the index in `words` of the subcommand of the git at words[k] — its first word that is neither an
    option nor the value of an option that takes one, options skipped exactly as git_call reads them (so the value of
    `--namespace`, `-C`, `--git-dir` … that happens to be the literal `config` is not mistaken for the subcommand:
    `git --namespace config --namespace --get config core.pager …` sets core.pager). len(words) if git has none."""
    i = k + 1
    while i < len(words) and ((words[i].startswith("-") and words[i] != "--") or REDIRECTION.match(words[i])):
        opt = words[i]
        if m := REDIRECTION.match(opt):
            i += 2 if m.end() == len(opt) else 1
            continue
        name, eq, _ = opt.partition("=")
        takes = name in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source",
                         "--shallow-file") and not eq
        i += 2 if takes else 1
    return i


def brace_list(text: str, blanks: bool = True) -> bool:
    """A brace list or sequence bash expands (`{a,b}`, `{x..y}`; not `${…}`) in the text: each `{…}` with no brace
    inside, found in linear time, holds a comma or `..` (round 6: one regex backtracked, quadratic). With `blanks`
    off, a group holding a blank doesn't count (a word's own braces)."""
    for m in re.finditer(r"\{([^{}]*+)\}", text):
        body = m.group(1)
        if (m.start() and text[m.start() - 1] == "$") or (not blanks and re.search(r"\s", body)):
            continue
        if "," in body or ".." in body:
            return True
    return False


def braced(text: str) -> str | None:
    """The text with each brace-expanded word's alternatives added after it (round 1: `export {GIT_DI,X}R=…`), or
    None past the cap."""
    extra = []
    for word in text.split():  # word by word: one regex over the whole text backtracks on a long word (round 4)
        if "{" not in word or not brace_list(word, blanks=False):
            continue
        alts = brace_expanded(word)
        if alts is None:
            return None
        extra += alts
    return text + (" " + " ".join(extra) if extra else "")


BUILT_PIECE = re.compile(r"\$\(|`|[<>]\(|(?:^|/)git[$`*?\[{]")


class _BuiltWord:
    """A word holding a substitution, a brace list or git glued to an expansion (round 6: the brace part in linear
    time)."""
    @staticmethod
    def search(word: str) -> bool:
        return bool(BUILT_PIECE.search(word)) or ("{" in word and brace_list(word, blanks=False))


BUILT_WORD = _BuiltWord()


READ_TAKES = {"-p", "-d", "-t", "-n", "-N", "-u", "-i", "-C", "-c", "-O", "-s"}  # read's and mapfile's valued options


def env_bundle(word: str) -> str | None:
    """HARN-051 R2 fix: what env's bundled short options take next (`-iu NAME`, `-vC DIR`, `-iS STRING`): "u" a
    name, "S" a string, "value" another option's value; None when the bundle takes nothing next (its value glued,
    `-uNAME`) or the word is no bundle. (`env -vC . "${X}E=…" git commit` read `.` as the command env runs.)"""
    if not re.fullmatch(r"-[A-Za-z0-9]{2,}", word):
        return None
    for j, c in enumerate(word[1:], 2):
        if c in "uCSghpU":
            return None if word[j:] else ("u" if c == "u" else "S" if c == "S" else "value")
    return None


def setter_names(words: list[str]) -> list[str]:
    """The words a setter takes as names (round 2): printf's -v operand; read's, mapfile's and getopts' name
    operands; every operand's name part for the others, and a nameref's value too. One pass (round 5: linear): each
    setter's words run to the next setter."""
    names: list[str] = []
    mode, skip, operands, nameref, after_v, target = "", False, 0, False, False, False
    for k, x in enumerate(words):
        prev = words[k - 1] if k else ""  # (HARN-051: the word before, for env's -u)
        if target:
            target = False
            continue
        if (m := REDIRECTION.match(x)) and not x.startswith("-"):
            target = m.end() == len(x)  # round 6: a redirection and its target are no names
            continue
        if x in LOCATION_SETTERS:
            mode, skip, operands, after_v = x, False, 0, False
            nameref = False
            continue
        if not mode:
            continue
        if mode == "printf":
            if after_v:
                names.append(x)
            elif x.startswith("-v") and len(x) > 2:
                names.append(x[2:])
            after_v = x == "-v"
        elif mode in ("read", "mapfile", "readarray", "getopts"):
            if skip:
                skip = False
            elif x in READ_TAKES:
                skip = True
            elif not x.startswith("-"):
                operands += 1
                if mode != "getopts" or operands > 1:
                    names.append(x)
        elif mode == "eval":
            if not re.fullmatch(r"\$\(.*\)", x, re.S):
                names.append(x)
        elif mode == "env" and not after_v and not skip and not x.startswith("-") and not re.search(r"[=$`]", x):
            # HARN-051: the command env runs (`env FOO=1 bash -c '…'`): its words are no names env sets. (R2 fix: but
            # one that sets names in turn, `/usr/bin/env`, `sudo`, `doas`: `env A=1 sudo "${X}E=…" git commit`)
            mode = "env" if Path(x).name in ("env", "sudo", "doas") else ""
        elif mode == "env" and (skip or x in ENV_TAKES or env_bundle(x) in ("u", "value")):
            if skip and (prev in ("-u", "--unset") or env_bundle(prev) == "u"):
                names.append(x)  # -u's name, read as a name as before
            skip = not skip  # another option's value: nothing env sets
        elif mode == "env" and (x in ("-S", "--split-string") or env_bundle(x) == "S"):
            after_v = True  # its string read as before, every name part in it (shell_scripts judges it as a script)
        else:
            after_v = False if mode == "env" else after_v
            if re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", x):
                nameref = True
            if not x.startswith("-"):
                names.append(x if nameref else x.partition("=")[0])
    return names


def expands(text: str) -> bool:
    """Round 2, the coordinator's rule: an expansion or a backtick outside single quotes (in double quotes too), or a
    glob or a brace list outside any quotes."""
    quote, i = "", 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            i += 1
        elif c == "`" or (c == "$" and i + 1 < len(text) and re.match(r"[({\w@*#?$!'\"-]", text[i + 1])):
            return True
        elif quote == '"':
            quote = "" if c == '"' else quote
        elif c in "'\"":
            quote = c
        elif c in "*?[":
            return True
        i += 1
    return "{" in text and brace_list(unquoted(text), blanks=False)


# A double-quoted variable that is the whole value of git's own -C, --git-dir, --work-tree or --namespace is one word
# and can add no subcommand (main's tests use `git --git-dir "$GD" log`): no expansion to the rule above.
OPTION_VALUE = re.compile(r"(?<![^\s;&|(])(?:--git-dir|--work-tree|--namespace|-C)(?:=|[ \t]+)\"\$\{?[A-Za-z_]\w*\}?\"")


def sets_location(text: str) -> bool:
    """The command may set one of git's location variables: an assignment to one (`NAME=`, `NAME+=`, `${NAME:=…}`),
    a name given to a word that sets or exports (export, declare, read, printf -v, for, env …) or as another
    variable's value (a nameref), a name spelled with a brace, or a name a setter builds ($…, `…`)."""
    flat = braced(re.sub(r"['\"\\]", "", text))
    if flat is None:
        return True
    if LOCATION_ASSIGN.search(flat) or LOCATION_BRACE.search(flat) or re.search(rf"(?i)=(?:{_NAMES})(?!\w)", flat):
        return True
    for segment in segments(flat):
        words = [OPENERS.sub("", w) for w in segment.split()]
        if not any(w in LOCATION_SETTERS for w in words):
            continue
        if LOCATION_NAME.search(location_refs_out(segment)):  # (HARN-051: a reference sets nothing; a built name below)
            return True
        if any(re.search(r"[$`]", w) for w in setter_names(words)):
            return True  # a name the shell builds, set or exported (round 1: every setter, a nameref's value)
    return False


SETTER_WORD = re.compile(r"(?:export|declare|typeset|readonly|local|env|read|printf|getopts|let|mapfile|readarray)\b")
NAMEREF = re.compile(r"(?:declare|typeset|local)\s+(?:-\w+\s+)*-\w*n")


def setter_builds(cmd: str) -> bool:
    """location_problem's prefilter: a piece of the command (between separators) where a setter is followed by a word
    whose name part holds an expansion, or a nameref by any expansion. Only the first setter of a piece is searched
    from: what follows a later one follows the first too (round 4: linear, where one regex was quadratic)."""
    for piece in re.split(r"[\n;&|]", cmd):
        if "$" not in piece and "`" not in piece:
            continue
        if (m := SETTER_WORD.search(piece)) and re.search(r"(?<!\S)[^\s=]*[$`]", piece[m.end():]):
            return True
        if (m := NAMEREF.search(piece)) and re.search(r"[$`]", piece[m.end():]):
            return True
    return False


GIT_TAKES_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source",
                   "--shallow-file"}


def built_option_problem(cmd: str) -> str | None:
    """Round 5, the coordinator's rule, on any line: a git whose option slot, before its subcommand, holds a word the
    shell builds (an option word with an expansion, a backtick, a glob, a brace, a quote or a backslash; a value word
    with one of the first four outside quotes, which can split it into more words), and whose subcommand is off
    LOCATION_SAFE, built, or missing, is refused: the built word may be a location option."""
    if not re.search(r"[$`*?\[{'\"\\]", cmd):
        return None
    for segment in segments(cmd):
        words = raw_words(segment)
        lead = 0
        while lead < len(words) and (words[lead] in LEADING or ASSIGNMENT.fullmatch(OPENERS.sub("", words[lead])) or
                                     REDIRECTION.match(words[lead])):
            lead += 1
        k = 0
        while k < len(words):
            w = words[k]
            # (HARN-046: `[` and `[[`, the test builtins, are no program the shell builds: `[ "$a" = b ]` is no git)
            git = is_git_name(re.sub(r"['\"\\]", "", w)) or (k == lead and w not in ("[", "[[") and
                                                                 bool(re.search(r"[$`*?\[]", w)))
            if not git:  # round 6: git spelled with quotes, or a program the shell builds, as the lead word
                k += 1
                continue
            i, built = k + 1, False
            while i < len(words):
                x = words[i]
                plain = re.sub(r"['\"\\]", "", x)
                if REDIRECTION.match(plain) and not plain.startswith("-"):
                    i += 2 if REDIRECTION.match(plain).end() == len(plain) else 1
                    continue
                shaped = bool(re.search(r"[$`*?\[{'\"\\]", x))
                if not plain.startswith("-") and not shaped:
                    break  # the subcommand, spelled out
                if not plain.startswith("-"):
                    built = True  # a built word where an option or the subcommand goes
                    i += 1
                    continue
                if shaped:
                    built = True
                name, eq, _ = plain.partition("=")
                if name in GIT_TAKES_VALUE and not eq:
                    if i + 1 < len(words) and re.search(r"[$`*?\[{]", unquoted(words[i + 1])):
                        built = True  # a value that can split into more words
                    i += 1
                i += 1
            k = max(k + 1, i)  # the next git is read from where this one's options ended (round 6: linear)
            if not built:
                continue
            sub = re.sub(r"['\"\\]", "", words[i]) if i < len(words) else None
            if sub is None or sub not in LOCATION_SAFE:
                return LOCATION_BUILT_WHY
    return None


SETTER_ANY = re.compile(r"(?<!\S)(?:\S*/)?(?:export|declare|typeset|local|readonly|env|read|printf|set|mapfile|readarray|"
                        r"eval)(?!\S)|(?<![\w$])[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=|\}\+?=")
class _BraceBuilds:
    @staticmethod
    def search(text: str) -> bool:
        return brace_list(text)


BRACE_BUILDS = _BraceBuilds()  # sequences and lists, quoted blanks included (round 6: linear)
NAMEREF_ANY = re.compile(r"(?<!\S)(?:declare|typeset|local)(?:\s+-\w+)*\s+-\w*n")


def built_name_problem(cmd: str) -> str | None:
    """Round 5, the coordinator's rule: a line with a hook-running git or one the guard can't name, and a setter
    anywhere (a word that sets or exports, or an assignment), and either a brace list or sequence anywhere (quoted or
    not, escapes ignored) or a nameref with any expansion anywhere, may build a location variable's name: refused."""
    if "{" not in cmd and "-" not in cmd:
        return None
    flat = re.sub(r"['\"\\]", "", cmd)
    braces = "{" in flat and bool(BRACE_BUILDS.search(flat))
    nameref = not braces and ("$" in cmd or "`" in cmd) and bool(NAMEREF_ANY.search(flat))
    if (braces or nameref) and SETTER_ANY.search(flat) and hooked_somewhere(scan_text(cmd), 0):
        return LOCATION_BUILT_WHY
    return None


def built_setter_problem(cmd: str) -> str | None:
    """Round 6, the coordinator's rule: on a line with a hook-running git or one the guard can't name, a setter (by
    its basename: `/usr/bin/env`) whose names, read from the words as written (a substitution kept), hold an expansion
    or a backtick: the name may be a location variable's. printf's names are its -v operand, read's its name
    operands; redirections and their targets are no names."""
    if not ("$" in cmd or "`" in cmd) or not SETTER_WORD.search(cmd):
        return None
    found = False
    for segment in segments(cmd):
        words, skip = [], False
        for w in raw_words(segment):
            plain = re.sub(r"['\"\\]", "", w)
            if skip:
                skip = False
                continue
            if (m := REDIRECTION.match(plain)) and not plain.startswith("-"):
                skip = m.end() == len(plain)
                continue
            name = Path(re.sub(r"^[({!]+", "", plain)).name  # a substitution's own words are no setter here
            words.append(name if name in LOCATION_SETTERS and not re.match(r"[`$]", w) else w)
        if any(re.search(r"[$`]", n) for n in setter_names(words)):
            found = True
            break
    return LOCATION_BUILT_WHY if found and hooked_somewhere(scan_text(cmd), 0) else None


# HARN-051: a plain reference to a location variable, `$GIT_DIR` or `${GIT_DIR}` (no operator: `${GIT_DIR:=x}` sets it)
LOCATION_REF = re.compile(rf"(?i)\$(?:\{{(?:{_NAMES})\}}|(?:{_NAMES})(?!\w))")


def location_refs_out(flat: str) -> str:
    """HARN-051: the text with each plain reference to a location variable taken out: reading one (`echo "$GIT_DIR"`)
    names no other location and points no git anywhere; an assignment, a setter, an option or a name as text stay."""
    return LOCATION_REF.sub("", flat) if "$" in flat else flat


def location_problem(cmd: str) -> str | None:
    """HARN-041: a git command that runs the project's hooks or writes history (any subcommand off LOCATION_SAFE, an
    alias, one the shell builds), pointed at another git directory, work tree or index by its own options; or such a
    git, or any program but a few builtins, on a line that sets one of git's location variables (LOCATION_VARS),
    anywhere on it. A line that names another location (an option or a variable, as text) refuses a git whose
    subcommand or options the shell builds, and a program that runs a script. Commands without that text are not
    read further."""
    budget_start(cmd)
    shell = scan_text(cmd, shell_only=True)  # round 12: a body only a file or an interpreter reads is no shell line
    if why := built_name_problem(shell) or built_option_problem(shell) or built_setter_problem(shell):
        return why
    if re.search(r"(?i)\b(?:init|clone)\b", re.sub(r"['\"\\]", "", cmd)) and (why := init_scan(scan_text(cmd))):
        return why
    flat = re.sub(r"['\"\\]", "", cmd)
    # (HARN-051: a reference to a location variable names nothing on a line that runs no git that runs hooks)
    refs = location_refs_out if "$" in flat and LOCATION_REF.search(flat) and not hooked_somewhere(scan_text(cmd), 0) \
        else (lambda t: t)
    if not LOCATION_TEXT.search(refs(flat)) and not ("{" in flat and BRACE_BUILDS.search(flat)) and \
            not setter_builds(cmd) and not (("$(" in cmd or "`" in cmd) and re.search(r"\bgit\b", flat)) and \
            not re.search(r"\b(?:init|clone)\b", flat):
        return None
    text = scan_text(cmd)
    flat = braced(re.sub(r"['\"\\]", "", text))
    named, env = flat is None or bool(LOCATION_TEXT.search(refs(flat))), sets_location(text)
    if named or env:
        # Round 2, the coordinator's simpler rule: on a line that names or sets another location, any expansion
        # outside single quotes, or xargs or parallel, may build a git the guard can't name: refused. The command is
        # read with its heredoc bodies and without them (an apostrophe in a body can't hide one).
        if any(expands(OPTION_VALUE.sub("", t)) for t in (cmd, text)) or \
                re.search(r"(?:^|[\s;&|(])(?:\S*/)?(?:xargs|parallel)(?=$|[\s;&|)])", cmd):
            return LOCATION_ENV_WHY if env else LOCATION_BUILT_WHY
        if not hooked_somewhere(scan_text(cmd), 0):
            named = env = False  # a mention or a setting alone, with no git that runs hooks: only moved gits judged
    return location_scan(text, named, env, 0)


# HARN-052 S3: the directory the session's shell is in, as the hook event gives it (Claude Code keeps it between calls);
# None: the project's root
HOOK_CWD: list[str | None] = [None]
GIT_DIR_START_WHY = ("QA-2: a git that runs the project's hooks or writes history may not start inside the git dir "
                     "(.git): the project's hooks path is relative, and from there git finds no hook, so none runs; "
                     "run it from the work tree")
# a line that may change the directory a git starts in: cd, pushd, chdir, git's -C, env's -C or --chdir, CDPATH
# (HARN-052 R8: and popd, which changes to a directory the stack holds)
DIR_MOVES = re.compile(r"(?:^|[\s;&|(){}`!])(?:cd|pushd|popd|chdir)(?=$|[\s;&|()`])|(?:^|\s)-[a-zA-Z0-9]*[CDw]|--ch|"
                       r"--wd|CDPATH|-(?:exec|ok)dir\b|"
                       r"(?:^|\s)-[a-zA-Z0-9]*S|--sp")  # (R5: env's split string, which may hold its -C)
# text that names the git dir: a `.git` path part, or what prints or names it (`git rev-parse --git-dir`, GIT_DIR)
GIT_DIR_TEXT = re.compile(r"(?i)(?:^|[/\s=:(`<>;&|{,])\.git(?=$|[/\s)`;&|},<>])|--(?:absolute-)?git-dir|"
                          r"--git-common-dir|--git-path|GIT_DIR|GIT_COMMON_DIR")
# the variables a directory change reads (cd's home and `-`, CDPATH) or DIR_FORMS names, set on the line: not a
# reference (`$HOME`). (HARN-052 R8: and bash's DIRSTACK, whose entries popd and pushd change to: `pushd . &&
# DIRSTACK[1]=.git && popd && git push` started the push in the git dir)
DIR_VARS_SET = re.compile(r"(?<![$\w{.])(?:HOME|OLDPWD|PWD|CDPATH|TMPDIR|DIRSTACK)(?:\[[^\]]*\])?\+?=|"
                          r"(?<![\w-])(?:export|declare|typeset|local|readonly|read|for|unset|mapfile|readarray|let|"
                          r"printf)(?![\w-])[^;&|\n]*(?<![$\w{.])(?:HOME|OLDPWD|PWD|CDPATH|TMPDIR|DIRSTACK)(?!\w)")
# a command word the shell builds, given a hook-running subcommand (`$G push`, `"$(echo git)" commit`)
BUILT_HOOKED = re.compile(r"[$`)}]\S*\s+(?:-\S+\s+)*(?:" + "|".join(sorted(HOOKED_GIT)) + r")(?![\w-])")
# programs that make a symbolic link (a directory change through it can't be resolved before the line runs)
LINKS = re.compile(r"(?:^|[\s;&|(){}`!/])(?:ln|link|g?cp\s+(?:-\S*\s+)*-\S*s|cp\s+.*--symbolic-link)(?=$|[\s;&|)])")
SUDO_TAKES = {"-u", "-g", "-h", "-p", "-r", "-t", "-T", "-U", "-C", "-R", "--user", "--group", "--host", "--prompt",
              "--role", "--type", "--command-timeout", "--other-user", "--close-from", "--chroot"}
NS_TAKES = {"-t", "--target", "-S", "--setuid", "-G", "--setgid", "-R", "--root", "--map-user", "--map-group",
            "--propagation", "--setgroups", "--kill-child"}
# (R3: programs that hand a git its directory at run time: xargs, parallel, find's -exec and -execdir, a loop over a
# glob; on a line that changes directory and runs a hook-running git, refused)
RUNTIME_DIRS = re.compile(r"(?:^|[\s;&|(`!/])(?:xargs|parallel|find)(?=$|[\s;&|)])|-(?:exec|ok)dir\b|"
                          r"\bfor\s+\w+\s+in\b[^;&|\n]*[*?\[{]")
RUNTIME_PROGRAMS = {"xargs", "parallel", "find"}
# R6: what a runtime program may run that starts a git elsewhere: a directory change, a runner that changes directory,
# a shell or an interpreter (git itself is read by is_git_name)
RUNTIME_RUNS = {"cd", "pushd", "popd", "chdir", "env", "sudo", "doas", "unshare", "nsenter", "runuser", "su", "chroot",
                "setpriv", "eval", "exec", "source", "."}
MAX_DIR_MOVES = 256  # the most directory changes read on a line that runs a hook-running git; past it, refused


def runtime_dirs(text: str, flat: str) -> bool:
    """HARN-052 R6: RUNTIME_DIRS' programs that may hand a git its directory at run time: find's -execdir or -okdir, a
    loop over a glob, or xargs, parallel or find running git, a directory change, a runner that changes directory, a
    shell or an interpreter (`ls -d .gi* | xargs -I% git -C % push`), not one running sed, wc or a formatter on
    files (`grep -rlw a src | xargs sed -i s/a/b/ && git commit -am x`, which main let through)."""
    if re.search(r"-(?:exec|ok)dir\b|\bfor\s+\w+\s+in\b[^;&|\n]*[*?\[{]", flat):
        return True
    for segment in segments(text):
        for words in word_lists(segment):
            names = [Path(OPENERS.sub("", w)).name for w in words]
            k = next((i for i, n in enumerate(names) if n in RUNTIME_PROGRAMS), None)
            # (parallel runs its arguments as commands when it is given none, `parallel ::: 'git -C .git push'`; a
            # runtime program run by another, `xargs xargs`, takes its command from the input; a command word the
            # shell builds, `xargs "$G" -C`, may be any of these)
            if k is not None and (names[k] == "parallel" or any(
                    is_git_name(w) or n in RUNTIME_RUNS or n in RUNTIME_PROGRAMS or n in SCRIPT_SHELLS or
                    INTERPRETERS.fullmatch(n) or STDIN_PROGRAMS.fullmatch(n) or w[:1] in ("$", "`")
                    for w, n in zip(words[k + 1:], names[k + 1:]))):
                return True
    return False
ENV_CHDIR = re.compile(r"--chdir=(.*)|-[a-zA-Z0-9]*C(.+)", re.S)
# the directories a shell may build that start a git in the work tree, the home, a temporary or the current directory
DIR_FORMS = re.compile(r"\$\(git rev-parse --show-toplevel\)|`git rev-parse --show-toplevel`|\$\(pwd\)|`pwd`|"
                       r"\$(?:HOME|OLDPWD|PWD|TMPDIR)(?!\w)|\$\{(?:HOME|OLDPWD|PWD|TMPDIR)\}")


def start_moves(words: list[str]) -> list[tuple[str, str | None]]:
    """HARN-052 S3: each directory change in a segment's words, in order: ("cd", target) for cd, pushd or chdir (None:
    no target, `-`, the home or OLDPWD), ("C", path) for each git's -C options joined as git joins them, ("C", dir)
    for env's -C or --chdir."""
    out: list[tuple[str, str | None]] = []
    covered = 0
    for k, w in enumerate(words):
        name = OPENERS.sub("", w)
        if name in ("cd", "pushd", "chdir"):
            j = k + 1
            # (R5: and a redirection before the directory, as bash takes it out, `cd 2>/dev/null .git`)
            # (R6: and pushd's -n, which puts the directory on the stack for a later pushd or popd, `pushd -n .git &&
            # pushd`, and the stack's +N/-N)
            while j < len(words) and (re.fullmatch(r"-[LPe@n]+|--|[+-][0-9]+", words[j]) or REDIRECTION.match(words[j])):
                m = REDIRECTION.match(words[j])
                j += 2 if m and m.end() == len(words[j]) else 1
            target = words[j] if j < len(words) and words[j] not in ("-", ")", "}", "&&", "||", "|", ";") else None
            out.append(("cd", target))
        elif is_git_name(w) and k >= covered:
            # (HARN-052 R8: a word an earlier git's options took, `git -C git> git -C git> …`, is no git of its own:
            # each word read once, linear)
            parts, i = [], k + 1
            # (R5: git's options read as git_sub_index reads them: a redirection between them skipped, `git 2>/dev/null
            # -C .git push`, and --shallow-file's value)
            while i < len(words) and ((words[i].startswith("-") and words[i] != "--") or REDIRECTION.match(words[i])):
                if m := REDIRECTION.match(words[i]):
                    i += 2 if m.end() == len(words[i]) else 1
                    continue
                if words[i] == "-C" and i + 1 < len(words):
                    parts.append(words[i + 1])
                    i += 2
                    continue
                i += 2 if words[i] in GIT_OPTION_TAKES else 1
            if len(parts) > MAX_DIR_MOVES:  # (linear: no path joined past the cap, which refuses the line anyway)
                out += [("C", "@MANY@")] * (MAX_DIR_MOVES + 1)
            elif parts:
                out.append(("C", os.path.join(*parts)))
            covered = i
        elif Path(name).name in ("env", "sudo", "unshare", "nsenter") and k >= covered:
            # (R2: a short bundle ending in the option, `env -iC dir`, an abbreviation, `--chd=dir`, and sudo's -D;
            # R3: each value read once, the words after it read on, sudo's other valued options skipped, and
            # unshare's and nsenter's -w/--wd; R5: a redirection between the options skipped, `env 2>/dev/null -C .git
            # git push`, env's split string read as its own words, `env -S '-C .git' git push`, and a program word
            # these options took as a value not read again, `env -u env -u env …` stays linear)
            covered = runner_moves(words, k + 1, Path(name).name, out)
    return out


def runner_moves(ws: list[str], j: int, prog: str, out: list[tuple[str, str | None]], depth: int = 0) -> int:
    """HARN-052 S3: the directory changes of env's, sudo's, unshare's or nsenter's options from ws[j] on, appended to
    out as ("C", dir); the index past its options. (R5: a redirection between them skipped; env's -S/--split-string
    string, which env splits into more of its own words, read as such, to a bounded depth.)"""
    letter, long_opt = {"env": ("C", "--chdir"), "sudo": ("D", "--chdir")}.get(prog, ("w", "--wd"))
    takes = SUDO_TAKES if prog == "sudo" else ENV_TAKES if prog == "env" else NS_TAKES
    while j < len(ws) and (ws[j].startswith("-") or "=" in ws[j] or REDIRECTION.match(ws[j])):
        x = ws[j]
        if (m := REDIRECTION.match(x)) and not x.startswith("-"):
            j += 2 if m.end() == len(x) else 1
            continue
        long_name = x.partition("=")[0]
        split = env_split_string(ws, j) if prog == "env" else None
        if split is not None:
            string, j = split
            # (HARN-052 R8: env's whitespace escapes are separators, `env -S'-C\\_.git' git push`, as runner_assignments
            # reads them)
            string = re.sub(r"\\[ _tnrfv]", " ", string)
            if depth < 2:
                try:
                    more = shlex.split(string, posix=True)
                except ValueError:
                    more = string.split()
                runner_moves(more, 0, prog, out, depth + 1)
            else:
                out.append(("C", None))
        elif x.startswith("--") and len(long_name) > 3 and long_opt.startswith(long_name):
            if "=" in x:
                out.append(("C", x.partition("=")[2]))
            elif j + 1 < len(ws):
                out.append(("C", ws[j + 1]))
                j += 1
        elif re.fullmatch(rf"-[a-zA-Z0-9]*{letter}", x) and j + 1 < len(ws):
            out.append(("C", ws[j + 1]))
            j += 1
        elif re.fullmatch(rf"-[a-zA-Z0-9]*{letter}.+", x, re.S):
            out.append(("C", x[x.index(letter) + 1:]))
        elif x in takes or (x.startswith("--") and "=" not in x and x in takes):
            j += 1
        j += 1
    return j


def env_split_string(ws: list[str], j: int) -> tuple[str, int] | None:
    """HARN-052 R5: env's -S or --split-string at ws[j] (`-S s`, `-Ss`, a short bundle ending in S, `--split-string=s`,
    abbreviated): its string and the index of the last word it took, or None."""
    x = ws[j]
    name = x.partition("=")[0]
    if x.startswith("--") and len(name) > 3 and "--split-string".startswith(name):
        return (x.partition("=")[2], j) if "=" in x else ((ws[j + 1], j + 1) if j + 1 < len(ws) else ("", j))
    if re.fullmatch(r"-[a-zA-Z0-9]*S", x):
        return (ws[j + 1], j + 1) if j + 1 < len(ws) else ("", j)
    if re.fullmatch(r"-[a-zA-Z0-9]*S.+", x, re.S) and not x.startswith("--"):
        return x[x.index("S") + 1:], j
    return None


def start_moves_of(text: str, depth: int = 0) -> list[tuple[str, str | None]] | None:
    """HARN-052 S3: start_moves over the text's segments (both readings of their words) and the scripts it runs, to
    MAX_SCRIPT_DEPTH; None once the scripts budget is spent."""
    out = [m for segment in segments(text) for words in word_lists(segment) for m in start_moves(words)]
    if depth >= MAX_SCRIPT_DEPTH:
        return out
    scripts = text_scripts(text)
    if scripts is None:
        return None
    for t in scripts:
        more = start_moves_of(t, depth + 1)
        if more is None:
            return None
        out += more
    return out


def in_git_dir(path: str) -> bool:
    """HARN-052 S3: a directory, its symlinks resolved, is the project's git dir or under it, or a `.git` part names one
    (`.GIT` on a case-insensitive disk)."""
    real = os.path.realpath(path)
    return any(inside(real, d) for d in git_dirs()) or any(part.lower() == ".git" for part in Path(path).parts)


def lands_in_git_dir(base: str, target: str) -> bool:
    """HARN-052 S3: a directory word, from `base`, may land in the git dir: a glob or a brace list any of whose
    readings has a part that may match `.git`, or a plain word that resolves there (`~/` read as the home)."""
    alts = brace_expanded(target) or [target]
    for alt in alts:
        if re.search(r"[*?\[]", alt):
            try:
                if any(fnmatch.fnmatchcase(".git", part.lower()) for part in alt.split("/")):
                    return True
            except re.error:
                return True
            continue
        if in_git_dir(os.path.join(base, os.path.expanduser(alt))):
            return True
    return False


# HARN-052 R5: what the shell expands in a directory word, each read as a gap between pieces: a parameter (its
# operator's word kept, `${E:-.git}`), a substitution's or a backquote's brackets
BUILT_GAPS = re.compile(r"\$\{[#!]?\w*(?:\[[^\]]*\])?(?::?[-=+?]|##?|%%?|//?|\^\^?|,,?)?|\$(?:\w+|[@*#?!$-])|\$\(|[(){}`]")


def built_piece_git(target: str) -> bool:
    """HARN-052 R5: a directory word the shell builds, one of whose literal pieces (between its expansions, a
    substitution's words included) may be or match the git dir's own name: `.git` glued to an expansion, `"$E".git`, a
    pattern, `$E.gi?`, `$(echo .gi?)`, a brace list; a pattern only when it starts with the dot, as bash's globs do."""
    for word in brace_expanded(target) or [target]:  # (bash expands a brace list first, `$E{.git,}`)
        for piece in re.split(r"[/\s|;&<>\"']+", BUILT_GAPS.sub("/", word)):
            piece = piece.lower()
            if piece == ".git" or (piece.startswith(".") and re.search(r"[*?\[]", piece) and glob_matches_git(piece)):
                return True
    return False


def glob_matches_git(pattern: str) -> bool:
    try:
        return fnmatch.fnmatchcase(".git", pattern)
    except re.error:
        return True


def built_var_git(cmd: str, target: str) -> bool:
    """R5: a directory read from a variable the line sets to a value the shell builds one of whose pieces is the git
    dir's name, `D="$E".git; cd "$D"`, `D=$(git rev-parse --show-cdup).git; cd $D` (GIT_DIR_TEXT reads `.git` after a
    separator only, so a URL's `$REPO.git` names nothing; the value is read only where a change reads the variable)."""
    for name in set(re.findall(r"\$\{?([A-Za-z_]\w*)", target)):
        for m in re.finditer(r"(?:^|(?<=[\s;&|({]))" + name + r"""=((?:"[^"]*"|'[^']*'|\$\([^)]*\)|`[^`]*`|\$(?!\()|[^\s;&|()"'`$])+)""", cmd):
            if built_piece_git(re.sub(r"['\"]", "", m.group(1))):
                return True
    return False


def git_dir_start_problem(cmd: str) -> str | None:
    """HARN-052 S3: a line that runs a git that runs the project's hooks or writes history (hooked_somewhere), started
    inside the git dir: the session's directory (HOOK_CWD) is in it, or a directory change on the line (start_moves,
    scripts included) lands in it, read from the session's directory and from where the line's earlier changes went
    (a symlink resolved, a glob or a brace list matched), or the shell builds its directory (a substitution, a
    variable) other than in DIR_FORMS on a line that names the git dir (GIT_DIR_TEXT), or the line sets a variable a
    change reads (DIR_VARS_SET)."""
    start = HOOK_CWD[0] or str(ROOT)
    here = in_git_dir(start)
    flat = re.sub(r"['\"\\]", "", cmd)
    if not here and not DIR_MOVES.search(flat):
        return None
    budget_start(cmd)
    text = scan_text(cmd)
    if not hooked_somewhere(text, 0):
        return None
    if here:
        return GIT_DIR_START_WHY
    # (a built directory, or a variable a change reads set on the line, only beside a git that plainly runs the hooks,
    # or a command word the shell builds given a hook-running subcommand: `ROOT=$(git rev-parse --show-toplevel); cd
    # "$ROOT"` in a deploy script that builds a word somewhere runs no such git)
    plain = any(runs_hooked_git(seg) for seg in segments(text)) or bool(BUILT_HOOKED.search(flat))
    named = bool(GIT_DIR_TEXT.search(flat))
    if plain and (DIR_VARS_SET.search(flat) or "cdable_vars" in flat):
        return GIT_DIR_START_WHY  # (R6: and cd reading a variable's value by its name, `shopt -s cdable_vars`)
    if LINKS.search(flat):
        return GIT_DIR_START_WHY  # (R1: a link the line makes doesn't exist yet to resolve, `ln -s .git g && git -C g push`)
    if plain and RUNTIME_DIRS.search(flat) and runtime_dirs(text, flat):
        return GIT_DIR_START_WHY  # (R3: a directory handed at run time, `ls -d .gi* | xargs -I% git -C % push`)
    # (the plain forms DIR_FORMS names, as one word: unquoted, `$(git rev-parse --show-toplevel)` is three; R6: glued
    # to the path after it, which blanks around the form cut off, `cd $(pwd)/.git`, `cd $PWD/.git`)
    moves = start_moves_of(DIR_FORMS.sub("@DIR_FORM@", text))
    if moves is None:
        return SCRIPTS_WHY
    if len(moves) > MAX_DIR_MOVES:
        return GIT_DIR_START_WHY  # (fail-closed: each is resolved from where the earlier ones went, so it stays linear)
    cur: str | None = start
    seen: set[tuple[str | None, str]] = set()
    for kind, target in moves:
        if target is not None and re.search(r"[$`]", target) and plain:
            # a directory the shell builds, beside a git that plainly runs the hooks, on a line whose text names the git
            # dir (GIT_DIR_TEXT: `D=.git; cd "$D"`, `cd "$(git rev-parse --git-dir)"`); one built from other pieces is
            # not read (main's tests keep `git -C "$dir" commit` allowed), and later relative words are read from the
            # start only
            if named or built_piece_git(target) or built_var_git(cmd, target):
                return GIT_DIR_START_WHY
        if target is not None and "@DIR_FORM@" in target and not re.search(r"[$`]", target):
            # (R2: a plain form with a path after it, `cd "$PWD/.git"`: read from the start, the form's parts a `.git`
            # names wherever it stands; where the earlier changes went is then unknown)
            if lands_in_git_dir(start, target.replace("@DIR_FORM@", ".")):
                return GIT_DIR_START_WHY
            if kind == "cd":
                cur = None
            continue
        if target is not None and re.search(r"[$`]", target):
            target = None
        if target is None:
            if kind == "cd":
                cur = None  # (a directory the guard can't read: later relative words are read from the start only)
            continue
        for base in dict.fromkeys((start, cur or start)):
            if (base, target) not in seen:
                seen.add((base, target))
                if lands_in_git_dir(base, target):
                    return GIT_DIR_START_WHY
        if kind == "cd" and cur is not None:
            cur = None if re.search(r"[*?\[{]", target) else os.path.normpath(
                os.path.join(cur, os.path.expanduser(target)))
    return None


def hooked_somewhere(text: str, depth: int) -> bool:
    """The text may run a git that runs the project's hooks or writes history, or one the guard can't name: a git
    whose subcommand is off LOCATION_SAFE, built, or added by xargs; git-<name>; a word holding a substitution, a brace
    list or git glued to an expansion; a program the shell builds. Both readings of the words (round 8: punctuation
    glued to git); a word that may be a script is read the same way, and past the depth, one naming git counts."""
    for segment in segments(text):
        for words in word_lists(segment):
            if hooked_words(words, depth):
                return True
    if depth >= MAX_SCRIPT_DEPTH:
        return deep_git(text)
    scripts = text_scripts(text)  # round 9: each script the text runs, once (round 2: `<<<'git …'`)
    return scripts is None or any(hooked_somewhere(t, depth + 1) for t in scripts)


def script_scan(text: str, depth: int, scan, why: str):
    """Round 9: the scripts a text runs, each read by `scan` once at the next depth; past the depth a script that
    names git refuses with `why`, and a spent budget refuses (SCRIPTS_WHY)."""
    if depth >= MAX_SCRIPT_DEPTH:
        return why if deep_git(text) else None
    scripts = text_scripts(text)
    if scripts is None:
        return SCRIPTS_WHY
    for t in scripts:
        if found := scan(t, depth + 1):
            return found
    return None


def hooked_words(words: list[str], depth: int) -> bool:
    if any(BUILT_WORD.search(w) for w in words):
        return True
    feeds = any(Path(OPENERS.sub("", w)).name in ("xargs", "parallel") for w in words)
    for k, w in enumerate(words):
        if any(c.isspace() for c in w):
            continue
        if is_git_name(w):
            _, sub, built = git_call(words, k)
            if built or (sub is None and feeds) or (sub is not None and sub not in LOCATION_SAFE):
                return True
        elif Path(OPENERS.sub("", w)).name.startswith("git-"):
            return True
    kept = [w for w in words if w and not any(c.isspace() for c in w)]
    lead = 0
    while lead < len(kept) and (kept[lead] in LEADING or ASSIGNMENT.fullmatch(OPENERS.sub("", kept[lead])) or
                                REDIRECTION.match(kept[lead])):
        lead += 1
    return lead < len(kept) and bool(re.search(r"[$`*?\[{]", OPENERS.sub("", kept[lead]))) and \
        kept[lead] not in ("[", "[[")


MAX_SCRIPT_DEPTH = 3
SCRIPT_SHELLS = SHELLS | {"ash", "mksh", "fish", "tcsh", "csh", "busybox"}
SHELL_TAKES = {"-o", "+o", "-O", "+O"}
COMMAND_C = {"su", "runuser", "flock", "sudo", "doas", "script", "sg", "newgrp", "capsh"}
WORDS_RUN = {"xargs", "parallel", "watch"}
INLINE_VARS = {"GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "EDITOR", "VISUAL", "PAGER", "GIT_PAGER", "MANPAGER",
               "PROMPT_COMMAND", "GIT_EXTERNAL_DIFF", "GIT_SSH_COMMAND", "GIT_SSH", "GIT_ASKPASS", "SSH_ASKPASS",
               "GIT_PROXY_COMMAND", "BASH_ENV", "ENV", "LESSOPEN", "LESSCLOSE", "GIT_CONFIG_PARAMETERS"}
# Round 11, the coordinator's fed rule: programs that may read a script on their standard input, matched by basename
# on the line's words (never a pattern over the raw text).
RECEIVERS = SCRIPT_SHELLS | COMMAND_C | WORDS_RUN | {".", "source", "eval", "env", "su", "runuser", "sudo", "doas",
                                                     "newgrp", "sg", "capsh", "script"}
PIPE_WORD = re.compile(r"[();<&]*\|&?[();<>&]*")
SCRIPTS_WHY = ("QA-2: this command holds more nested scripts than the guard reads in its budget (HARN-041); write the "
               "script to a file and run that, or split the command")


def interpreter_lines(script: str) -> str:
    """An interpreter's -c/-e program read for the shell commands it may run: each quoted string or parenthesised
    call on a line of its own (round 9)."""
    return re.sub(r"[\"'()`;]", "\n", script)


def long_value(words: list[str], k: int, *options: tuple[str, int]) -> str | None:
    """Round 11: the value of a long option given as any prefix GNU getopt accepts (at least `least` characters, the
    shortest unique one or fewer, read fail-closed), glued after `=` or as the next word; None if words[k] is none."""
    name, eq, value = words[k].partition("=")
    for full, least in options:
        if len(name) >= least and full.startswith(name):
            return value if eq else (words[k + 1] if k + 1 < len(words) else None)
    return None


def script_texts(words: list[str]) -> list[str]:
    """Round 9, the coordinator's positive list: the texts of these words that a program runs as a script. A shell's
    words after an option cluster holding c; eval's words joined; trap's action; the -c or --command operand of su,
    runuser, flock, sudo, doas, script and the like; env -S; find's -exec and -ok commands; what xargs, parallel and
    watch run; an interpreter's -c or -e program; an editor, pager or prompt variable's value (INLINE_VARS,
    GIT_CONFIG_VALUE_*); a --command= or --exec= value, rebase's -x; git's own -c values. A message, a pattern or any
    other program's operand is no script (programs outside the runner list: a known limitation)."""
    out: list[str] = []
    n = len(words)
    names = [re.sub(r"^[({!]+", "", w).rsplit("/", 1)[-1] for w in words]
    rebase = "rebase" in words
    seen: set[str] = set()  # round 10: a runner that reads to the end of the words is read at its first word only;

    def first(kind: str) -> bool:  # a later one falls inside that range (no quadratic work on repeats)
        new = kind not in seen
        seen.add(kind)
        return new
    taken = 0  # round 11: the words a shell's option run took as options or values are no shells themselves
    for j, w in enumerate(words):
        name = names[j]
        if name in SCRIPT_SHELLS and j >= taken:
            k, has_c = j + 1, False
            while k < n and words[k][:1] in "-+" and words[k] not in ("-", "--"):
                has_c = has_c or bool(re.fullmatch(r"[-+][A-Za-z]*c[A-Za-z]*", words[k]))
                k += 2 if words[k] in SHELL_TAKES else 1
            taken = k
            if has_c:
                out += words[k:k + 1]
                if first("shell"):
                    out += [x for x in words[k + 1:] if re.search(r"\s", x)]
        elif name == "eval":
            if first("eval"):
                out.append(" ".join(words[j + 1:]))
        elif name == "trap":
            out += [x for x in (next((words[k] for k in range(j + 1, n) if not words[k].startswith("-")), ""),) if x]
        elif name in COMMAND_C and first("command_c"):
            for k in range(j + 1, n):
                x = words[k]
                if re.fullmatch(r"-[A-Za-z]*c", x) and k + 1 < n:
                    out.append(words[k + 1])
                elif m := re.fullmatch(r"-[A-Za-z]*c(.+)", x, re.S):  # round 12: glued, as env -S
                    out.append(m.group(1))
                elif (v := long_value(words, k, ("--command", 3), ("--session-command", 4))) is not None:
                    out.append(v)
        elif name == "env" and first("env"):
            for k in range(j + 1, n):
                x = words[k]
                if re.fullmatch(r"-[a-zA-Z0-9]*S", x) and k + 1 < n:  # round 10: -iS
                    out += env_s_readings(words[k + 1])  # (HARN-052 R8: and with env's escapes read)
                elif m := re.fullmatch(r"-[a-zA-Z0-9]*S(.+)", x, re.S):
                    out += env_s_readings(m.group(1))
                elif (v := long_value(words, k, ("--split-string", 3))) is not None:
                    out += env_s_readings(v)
        elif name == "find" and first("find"):
            k = j + 1
            while k < n:
                if words[k] in ("-exec", "-execdir", "-ok", "-okdir"):
                    e = k + 1
                    while e < n and words[e] not in (";", "+"):
                        e += 1
                    out.append(" ".join(words[k + 1:e]))
                    k = e
                k += 1
        elif name in WORDS_RUN:
            if first("words_run"):
                out.append(" ".join(words[j + 1:]))
        elif INTERPRETERS.fullmatch(name):
            for k in range(j + 1, n - 1) if first("interpreter") else ():
                if words[k] in ("-c", "-e", "-E", "--eval", "-p", "--print") or re.fullmatch(r"-[A-Za-z]*[ceE]", words[k]):
                    out.append(interpreter_lines(words[k + 1]))
        if (m := ASSIGNMENT.fullmatch(OPENERS.sub("", w))) and \
                (m.group(1).upper() in INLINE_VARS or re.fullmatch(r"(?i)GIT_CONFIG_VALUE_\d+", m.group(1))):
            out.append(m.group(3))
        if re.match(r"--(?:command|exec)=", w):
            out.append(w.partition("=")[2])
        if rebase and w in ("-x", "--exec") and j + 1 < n:
            out.append(words[j + 1])
        if is_git_name(w):
            k = j + 1
            while k < n and words[k].startswith("-"):
                if words[k] in ("-c", "--config-env") and k + 1 < n:
                    out.append(words[k + 1].partition("=")[2])
                    k += 2
                    continue
                if words[k].startswith("--config-env="):
                    out.append(words[k].partition("=")[2].partition("=")[2])
                k += 1
    return [t for t in (REDIRECTION.sub("", x) for x in out) if t.strip()]


def line_words(text: str) -> list[str]:
    """The text's words for the fed rule (round 11): unquoted punctuation (`|`, `;`, `&`, parentheses, redirections)
    split off, newlines and comments as blanks, compound commands and groups included; an unbalanced quote falls back
    to splitting at blanks and punctuation."""
    try:
        lex = shlex.shlex(text, posix=True, punctuation_chars=True)
        lex.whitespace_split, lex.commenters = True, ""
        return list(lex)
    except ValueError:
        return re.findall(r"[();<>|&]+|[^\s();<>|&]+", re.sub(r"['\"\\]", "", text))


def receiver(word: str) -> bool:
    """A word naming a program that may run its standard input as a script (RECEIVERS, an interpreter), by basename."""
    name = re.sub(r"[;)}]+$", "", re.sub(r"^[({!]+", "", word)).rsplit("/", 1)[-1]
    return name in RECEIVERS or bool(INTERPRETERS.fullmatch(name))


def fed_texts(text: str) -> list[str]:
    """Round 11, the coordinator's fed rule: echo and printf operands are scripts where a word after the line's first
    pipe names a receiver; here-strings where any word of the line does (heredoc bodies: `scan_text`)."""
    out: list[str] = []
    words_all = line_words(text)
    pipe = next((i for i, w in enumerate(words_all) if PIPE_WORD.fullmatch(w) and "||" not in w), None)
    piped = pipe is not None and any(receiver(w) for w in words_all[pipe + 1:])
    here = "<<<" in text and any(receiver(w) for w in words_all)
    if not piped and not here:
        return []
    for segment in segments(text):
        for words in word_lists(segment):
            names = [re.sub(r"^[({!]+", "", w).rsplit("/", 1)[-1] for w in words]
            if piped:  # the first echo or printf: a later one is among its operands (round 10)
                j = next((j for j, name in enumerate(names) if name in ("echo", "printf")), None)
                if j is not None:
                    out.append(" ".join(x for x in words[j + 1:] if not x.startswith("-") or " " in x))
            if here:
                for j, w in enumerate(words):
                    if w == "<<<" and j + 1 < len(words):
                        out.append(words[j + 1])
                    elif w.startswith("<<<") and len(w) > 3:
                        out.append(w[3:])
    return [t for x in out for t in dict.fromkeys((x, unescaped(x))) if t.strip()]


FED_ESCAPE = re.compile(r"\\(?:x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|0?([0-7]{1,3})|(.))", re.S)


def unescaped(text: str) -> str:
    """Round 12: a fed text as echo -e, printf or a POSIX echo writes it: `\\n` and the codes of a newline end a line;
    `\\t`, `\\r` and the other control characters are blanks (more words, never fewer)."""
    if "\\" not in text:
        return text

    def one(m: re.Match) -> str:
        if (letter := m.group(5)) is not None:
            return "\n" if letter == "n" else "\\" if letter == "\\" else " " if letter in "trvfabeEc" else m.group(0)
        code = int(m.group(4), 8) if m.group(4) else int(m.group(1) or m.group(2) or m.group(3), 16)
        char = chr(code) if code < 0x110000 else " "
        return char if char == "\n" or char >= " " else " "
    return FED_ESCAPE.sub(one, text)


_SCRIPT_CACHE: dict[str, list[str]] = {}
_BUDGET = [0, 0]  # bytes read again, limit


def budget_start(cmd: str) -> None:
    """A fail-closed bound on the script text the scans read again (round 9): about eight times the command."""
    _BUDGET[0], _BUDGET[1] = 0, max(8 * len(cmd), 1 << 16)
    if len(_SCRIPT_CACHE) > 4096:  # the scripts of a text don't change: kept across the rules and readings
        _SCRIPT_CACHE.clear()


def text_scripts(text: str) -> list[str] | None:
    """Every script the text's segments run, across both readings of their words, deduplicated, once per text; None
    once the budget is spent (round 9: work no longer multiplies per reading and depth)."""
    if text in _SCRIPT_CACHE:
        return _SCRIPT_CACHE[text]
    found: list[str] = []
    size = 0
    for segment in segments(text):
        for words in word_lists(segment):
            more = script_texts(words)
            found += more
            size += sum(map(len, more))
            if _BUDGET[1] and _BUDGET[0] + size > _BUDGET[1]:  # round 10: counted while collected
                _BUDGET[0] += size
                return None
    found += fed_texts(text)
    found = list(dict.fromkeys(found))
    _BUDGET[0] += sum(len(t) for t in found)
    if _BUDGET[1] and _BUDGET[0] > _BUDGET[1]:
        return None
    _SCRIPT_CACHE[text] = found
    return found


def deep_git(text: str) -> bool:
    """Round 8: past the depth the scans read, a script that still names git refuses (fail-closed)."""
    scripts = text_scripts(text)
    return scripts is None or any("git" in re.sub(r"['\"\\]", "", t).lower() for t in scripts)


def body_reader(outside: str, interpreters: bool) -> bool:
    """Round 12, the coordinator's fed rule for heredocs: a receiver word anywhere in the command outside its bodies
    (an interpreter only with `interpreters`). `.` counts where a command starts, as `git add .` reads no script."""
    for line in outside.split("\n"):
        words = line_words(line)
        for k, w in enumerate(words):
            if w == ".":
                if dot_starts(words, k):
                    return True
            elif receiver(w) and (interpreters or not INTERPRETERS.fullmatch(w.rsplit("/", 1)[-1])):
                return True
    # Round 17: a newline in quotes or backquotes ends no command (`x='a<newline>b' . /dev/stdin`, x=`…` . f): `.` is
    # also read on the lines joined at those newlines (both readings, stricter, never looser).
    if "." in outside and any(q in outside for q in "'\"`"):
        state, chars, i = "", [], 0
        while i < len(outside):
            c = outside[i]
            if c == "\\" and state != "'":
                chars.append(outside[i:i + 2])
                i += 2
                continue
            if state == "`" and c in " \t\n":
                c = "_"  # a backquoted command is one word with what it is glued to
            elif c == "\n" and state:
                c = " "
            elif state:
                state = "" if c == state else state
            elif c in "'\"`":
                state = c
            chars.append(c)
            i += 1
        joined = "".join(chars)
        if joined != outside:
            for line in joined.split("\n"):
                words = line_words(line)
                if any(w == "." and dot_starts(words, k) for k, w in enumerate(words)):
                    return True
    # Round 19: nor does a quoted or escaped parenthesis pair with a substitution's (`x=$(echo a$ '(')z . f`), nor do a
    # backquoted command's `;`, `|`, `&`, `<`, `>` or parentheses end its word (x=`true; echo` . f): `.` is also read with
    # those glued into their word, newlines in quotes joined, and once more with brackets glued as below too (a fourth
    # and fifth reading, never looser).
    if "." in outside and any(q in outside for q in "'\"`\\"):
        for glue in (False, True)[:1 + ("[" in outside or "${" in outside)]:
            state, depth, chars, i = "", 0, [], 0
            while i < len(outside):
                c = outside[i]
                if c == "\\" and state != "'":
                    pair = outside[i:i + 2]
                    chars.append("__" if pair[1:] in ("(", ")") or (state == "`" and pair[1:] in " \t\n;|&<>") else pair)
                    i += 2
                    continue
                if state == "`" and c in " \t\n;|&<>()":
                    c = "_"
                elif state and c in "()":
                    c = "_"
                elif c == "\n" and state:
                    c = " "
                elif state:
                    state = "" if c == state else state
                elif c in "'\"`":
                    state = c
                elif glue and (c == "[" or (c == "{" and outside[i - 1:i] == "$")):
                    depth += 1
                elif glue and c in "]}" and depth:
                    depth -= 1
                elif depth and c in " \t\n":
                    c = "_"
                chars.append(c)
                i += 1
            masked = "".join(chars)
            if masked != outside:
                for line in masked.split("\n"):
                    words = line_words(line)
                    if any(w == "." and dot_starts(words, k) for k, w in enumerate(words)):
                        return True
    # Round 18: nor do blanks or newlines in a subscript's `[…]`, a `${…}` or a `$[…]` (`a[1 + 1]=2 . f`, `x=${y#<newline>*}
    # . f`): `.` is also read with what those brackets hold glued into one word (a third reading, never looser).
    if "." in outside and ("[" in outside or "${" in outside):
        state, depth, chars, i = "", 0, [], 0
        while i < len(outside):
            c = outside[i]
            if c == "\\" and state != "'":
                chars.append(outside[i:i + 2])
                i += 2
                continue
            if state == "`" and c in " \t\n":
                c = "_"  # as above: quotes and backquotes joined too
            elif c == "\n" and state:
                c = " "
            elif state:
                state = "" if c == state else state
            elif c in "'\"`":
                state = c
            elif c == "[" or (c == "{" and outside[i - 1:i] == "$"):
                depth += 1
            elif c in "]}" and depth:
                depth -= 1
            elif depth and c in " \t\n":
                c = "_"
            chars.append(c)
            i += 1
        glued = "".join(chars)
        if glued != outside:
            for line in glued.split("\n"):
                words = line_words(line)
                if any(w == "." and dot_starts(words, k) for k, w in enumerate(words)):
                    return True
    return False


DOT_REDIRECTION = re.compile(r"[<>&|]*[<>][<>&|]*")  # round 16: a redirection operator word before a `.`
DOT_FD_NAME = re.compile(r"\{[A-Za-z_]\w*\}")  # round 17: `{fd}>/dev/null . f`
DOT_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=.*", re.S)  # round 17: `a[1]=2 . f`


def dot_starts(words: list[str], k: int) -> bool:
    """Round 16: the `.` at words[k] starts its command: first, after reserved words or operators, and also after
    assignments (`x=1 . /dev/stdin`), redirections with their targets (`2>/dev/null . f`) or a leading word's options
    (`time -p . f`), as bash reads them (stricter than before, never looser)."""
    if k == 0 or words[k - 1] in LEADING or re.fullmatch(r"[();<>|&]+", words[k - 1]):
        return True
    j = k - 1
    while j >= 0:
        w = words[j]
        if w in LEADING or re.fullmatch(r"[();|&]+", w):
            return True
        if j and DOT_REDIRECTION.fullmatch(words[j - 1]):  # round 17: before assignments (`2>a=b . f`)
            j -= 2  # a redirection's target and its operator, and the operator's fd number or {name} (round 17), not
            # an earlier redirection's target (`<&0 >/dev/null . f`, round 17)
            j -= j >= 0 and bool(words[j].isdigit() or DOT_FD_NAME.fullmatch(words[j])) and \
                not (j and DOT_REDIRECTION.fullmatch(words[j - 1]))
        elif DOT_ASSIGNMENT.fullmatch(w):  # round 17: `a[1]=2` too
            j -= 1
        elif j and re.fullmatch(r"[();<>|&]*\)[();<>|&]*", words[j - 1]):
            # round 17: a word glued to a `$(…)`, `$((…))` (`D=$(pwd)/x . f`, `>$(pwd)/l . f`), as at a `)`; round 18:
            # not an argument of a plain command word (`tar -czf b-$(date +%F).tgz .`)
            return not dot_glued_argument(words, j - 1)
        elif w.startswith("-") and j:  # round 17: every option of the leading word (`time -p -- . f`)
            while j and words[j - 1].startswith("-"):
                j -= 1
            return bool(j) and words[j - 1] in LEADING
        else:
            return False
    return True


def dot_glued_argument(words: list[str], close: int) -> bool:
    """Round 18: the word glued to the `$(…)` or `$((…))` that ends at words[close] is an argument: the substitution
    follows a literal start (`b-$`, not `D=$`, `a[$`, `-p$`), and the word before it, past options, is a plain command
    word or argument (not a reserved or leading word, an assignment, or a redirection's target). Anything else: no."""
    if words[close] not in (")", "))"):
        return False
    depth, p = 0, close
    while p >= 0:
        depth += words[p].count(")") - words[p].count("(")
        if depth <= 0:
            break
        p -= 1
    if depth != 0 or p < 1 or words[p] not in ("(", "((") or not re.fullmatch(r"(?:[\w.,:/+%@~^][\w.,:/+%@~^-]*)?\$",
                                                                                 words[p - 1]):
        return False
    w = p - 2
    while w >= 0 and words[w].startswith("-"):
        w -= 1
    return w >= 0 and bool(re.fullmatch(r"[\w.,:/+%@~^-]+", words[w])) and words[w] not in LEADING and \
        not (w and (DOT_REDIRECTION.fullmatch(words[w - 1]) or ")" in words[w - 1]))


_SCAN: dict[tuple, str] = {}
_DROP: list = [None]  # round 15: (seal, mode) while both_readings judges a reading with every body dropped


def scan_text(cmd: str, shell_only: bool = False) -> str:
    """The command as the scans read it (rounds 9 and 12): its heredoc bodies (heredoc_pieces: real starts only, an
    unended body kept as commands) stay, in place, where a receiver is anywhere in the command outside them
    (body_reader); otherwise every body is dropped (a file a cat writes, a message git reads). With `shell_only`, an
    interpreter keeps no body: the shell-only rules don't read Python as shell."""
    pieces = heredoc_pieces(cmd, *_DROP[0]) if _DROP[0] else heredoc_pieces(cmd)
    if len(pieces) == 1:
        return cmd
    if (hit := _SCAN.get((cmd, shell_only, _DROP[0]))) is not None:
        return hit
    outside = "".join(text for text, op in pieces if op < 0)
    keep = not _DROP[0] and body_reader(outside, not shell_only)
    text = "".join(t for t, op in pieces if keep or op < 0)
    if len(_SCAN) > 4096:
        _SCAN.clear()
    _SCAN[(cmd, shell_only, _DROP[0])] = text
    return text


def both_readings(rule, cmd: str) -> str | None:
    """Round 15: a rule that reads scan_text, judged as it reads (bodies kept where a receiver may read them, an unended
    body's lines read as commands) and again with every body dropped, each distinct reading once: an apostrophe in a
    kept body, or in lines read as commands, can't hide the commands outside them (stricter, never looser)."""
    if why := rule(cmd):
        return why
    if "<<" not in cmd:
        return None
    seen = {(scan_text(cmd), scan_text(cmd, True))}
    # Every body dropped: as the lexer ends them, then ending one only at its delimiter line, then at a line that
    # begins with the delimiter (where heredoc_span reads the lines as commands, a quote in them can hide the rest).
    for reading in ((True, 0), (False, 1), (False, 2)):
        _DROP[0] = reading
        try:
            if (key := (scan_text(cmd), scan_text(cmd, True))) in seen:
                continue
            seen.add(key)
            if why := rule(cmd):
                return why
        finally:
            _DROP[0] = None
    return None


def punct_words(segment: str) -> list[str]:
    """The segment's words with unquoted punctuation (parentheses, redirections, `&`) split off as words of their own,
    and no comment cut (round 7: `core)` or `core>/dev/null` is the word core). A quoted word keeps its punctuation."""
    try:
        lex = shlex.shlex(segment, posix=True, punctuation_chars=True)
        lex.whitespace_split, lex.commenters = True, ""
        return list(lex)
    except ValueError:
        return re.sub(r"['\"\\]", "", segment).split()


@functools.lru_cache(maxsize=1 << 12)
def word_lists(segment: str) -> tuple[list[str], list[str]]:
    """Both readings of a segment's words (round 7): as the shell joins them (`2>x` one word) and with unquoted
    punctuation split off (`core)` two words). A check refuses if either reading does."""
    try:
        plain = shlex.split(segment, posix=True)
    except ValueError:
        plain = re.sub(r"['\"\\]", "", segment).split()
    return (plain, punct_words(segment))  # cached (round 9): callers only read it


def init_scan(text: str, depth: int = 0) -> str | None:
    """Round 7: a git init or clone with an option git reads as --bare or --separate-git-dir, in either reading of the
    words, also inside a word holding a blank (a script a shell, eval, trap or flock runs), whatever the line names.
    Each segment is read once (a later option flags every earlier init)."""
    for segment in segments(text):
        for words in word_lists(segment):
            moves = [False] * (len(words) + 1)
            for k in range(len(words) - 1, -1, -1):
                moves[k] = moves[k + 1] or init_moves(words[k])
            for k, w in enumerate(words):
                if any(c.isspace() for c in w):
                    continue
                if is_git_name(w) and moves[k + 1]:
                    _, sub, _ = git_call(words, k, False)
                    if sub in ("init", "clone"):
                        return LOCATION_OPTION_WHY
    return script_scan(text, depth, init_scan, LOCATION_OPTION_WHY)


def init_moves(word: str) -> bool:
    """An init or clone option git reads as --bare or --separate-git-dir: any unique prefix of four characters or more
    (round 6)."""
    name = word.partition("=")[0]
    return (len(name) >= 3 and "--bare".startswith(name)) or \
        (len(name) >= 4 and "--separate-git-dir".startswith(name))  # round 7: `--b` is --bare's prefix to init


def location_scan(text: str, named: bool, env: bool, depth: int) -> str | None:
    """location_problem's reading of each segment, in both readings of its words (round 8: punctuation glued to git or
    its options); a word that may be a script (script_texts) is read the same way, with the line's findings, to a
    bounded depth, past which a word that still names git refuses (round 8)."""
    for segment in segments(text):
        loose = bool(re.search(r"[$`*?\[{]", unquoted(segment)))  # once per segment (round 1: quadratic)
        for words in word_lists(segment):
            if why := location_words(words, loose, named, env, depth):
                return why
    if named or env:
        # round 12: a script that sets a location variable itself is read as such (`su -c'GIT_DIR=x git commit'`)
        return script_scan(text, depth, lambda t, d: location_scan(t, named, env or sets_location(t), d),
                           LOCATION_ENV_WHY if env else LOCATION_BUILT_WHY)
    return None


def location_words(words: list[str], loose: bool, named: bool, env: bool, depth: int) -> str | None:
    kept = [w for w in words if w and not any(c.isspace() for c in w)]
    if (named or env) and any(BUILT_WORD.search(w) for w in words):
        # round 1: a substitution, a brace list or git glued to an expansion may be git, its options or its subcommand
        return LOCATION_ENV_WHY if env else LOCATION_BUILT_WHY
    feeds = any(Path(OPENERS.sub("", w)).name in ("xargs", "parallel") for w in kept)
    ahead = [False] * (len(words) + 1)  # a hook-running word after each position (round 2: once per segment)
    init_after = [False] * (len(words) + 1)  # an init option after each position (round 7: once per segment)
    for k in range(len(words) - 1, -1, -1):
        ahead[k] = ahead[k + 1] or words[k] in HOOKED_GIT
        init_after[k] = init_after[k + 1] or init_moves(words[k])
    for k, w in enumerate(words):
        if is_git_name(w):
            moved, sub, built = git_call(words, k, loose)  # every word: one holding a blank keeps its slot
            if sub is None and feeds:
                built = True  # round 1: xargs adds its options and subcommand
            if built and ahead[k + 1]:
                return LOCATION_BUILT_WHY  # round 1: a built option slot before a hook-running word
            unsafe = sub is not None and sub not in LOCATION_SAFE
            if sub in ("init", "clone") and init_after[k + 1]:
                return LOCATION_OPTION_WHY  # round 5: a new repository that is bare, or whose git dir is elsewhere
            if moved and (unsafe or built):
                return LOCATION_OPTION_WHY
            if built and (named or env):
                return LOCATION_BUILT_WHY
            if env and unsafe:
                return LOCATION_ENV_WHY
        elif env and not any(c.isspace() for c in w) and Path(OPENERS.sub("", w)).name.startswith("git-"):
            return LOCATION_ENV_WHY
    if not (named or env):
        return None
    if env and any(re.search(r"\$\(|`|[<>]\(", w) for w in words):
        return LOCATION_ENV_WHY  # a substitution runs a command of its own
    lead = 0
    while lead < len(kept) and (kept[lead] in LEADING or ASSIGNMENT.fullmatch(OPENERS.sub("", kept[lead])) or
                                REDIRECTION.match(kept[lead])):
        lead += 1
    if lead < len(kept):
        head = OPENERS.sub("", kept[lead])
        if re.search(r"[$`*?\[{]", head) and head not in ("[", "[["):
            return LOCATION_ENV_WHY if env else LOCATION_BUILT_WHY  # a program the shell builds may be git
        if env and not is_git_name(head) and head not in SETTLED:
            return LOCATION_ENV_WHY  # a program that may run git with these set
    return None


CONFIG_READS = {"--get", "--get-all", "--get-regexp", "--list", "-l", "get", "list"}
CONFIG_CORE = ("core.worktree", "core.bare", "core.hookspath")
CONFIG_WRITE_WHY = ("QA-2: core.worktree and core.bare decide where git's work tree is, and so where the project's hooks "
                    "run from, and the core section holds the hooks path: a git config call that names them (or the core "
                    "section) other than as a plain read, or that edits the config, is the person's call. Read a key "
                    "with `git config <key>` or `git config --get <key>` and nothing else")


CONFIG_PLAIN_READ = re.compile(r"[ \t]*git[ \t]+config(?:[ \t]+(?:--get|--get-all|--get-regexp|get))?[ \t]+"
                               r"(?i:core\.(?:worktree|bare|hookspath))[ \t]*|[ \t]*git[ \t]+config[ \t]+(?:--list|-l|list)[ \t]*")


def config_location_problem(cmd: str) -> str | None:
    """Round 5, the coordinator's rule for S6, keyed in round 6 on the git call: on a line that holds a location key
    word (worktree, bare, hookspath, or the word core; quotes and backslashes removed, any case), each segment where a
    git's subcommand is config, unknown or built must be exactly a plain read (CONFIG_PLAIN_READ). Round 7: inside a
    word holding a blank too (a script a shell, eval, trap or flock runs), to a depth of three."""
    flat = re.sub(r"['\"\\]", "", cmd).lower()
    if not (re.search(r"worktree|bare|hookspath", flat) or re.search(r"(?<![\w.-])core(?![\w.-])", flat)):
        return None
    budget_start(cmd)
    return config_location_scan(scan_text(cmd), 0)


def config_location_scan(text: str, depth: int) -> str | None:
    for segment in segments(text):
        if config_call(segment) and not CONFIG_PLAIN_READ.fullmatch(segment):
            return CONFIG_WRITE_WHY
    return script_scan(text, depth, config_location_scan, CONFIG_WRITE_WHY)


KNOWN_GIT = LOCATION_SAFE | HOOKED_GIT | {
    "init", "clone", "tag", "stash", "notes", "submodule", "worktree", "bisect", "apply", "format-patch", "send-email",
    "bundle", "commit-tree", "update-ref", "symbolic-ref", "hash-object", "write-tree", "read-tree", "update-index",
    "mktree", "mktag", "replace", "filter-branch", "sparse-checkout", "maintenance", "prune", "repack", "pack-refs",
    "request-pull", "mergetool", "difftool", "rerere", "citool", "gui", "instaweb", "column", "interpret-trailers",
    "mailinfo", "mailsplit", "cherry-pick", "revert", "am", "fast-export", "fast-import", "pack-objects",
    "unpack-objects", "index-pack", "verify-pack", "prune-packed", "multi-pack-index", "commit-graph", "credential",
    "fmt-merge-msg", "merge-file", "merge-tree", "merge-index", "stripspace", "get-tar-commit-id", "upload-pack",
    "receive-pack", "send-pack", "fetch-pack", "http-push", "daemon", "update-server-info", "imap-send", "p4", "svn",
    "cvsimport", "archimport", "quiltimport", "range-diff", "backfill", "last-modified", "repo"}


def config_call(segment: str) -> bool:
    """Round 6 (F6): the segment holds a git (spelled with quotes or escapes, or a lead word the shell builds) whose
    subcommand, after git's own options, is config (in any case), unknown to git (an alias may stand for config), or
    built by the shell."""
    for words in word_lists(segment):
        lead = 0
        while lead < len(words) and (words[lead] in LEADING or ASSIGNMENT.fullmatch(OPENERS.sub("", words[lead])) or
                                     REDIRECTION.match(words[lead])):
            lead += 1
        for k, w in enumerate(words):
            built_lead = k == lead and bool(re.search(r"[$`*?\[{]", w))
            if not (is_git_name(w) or built_lead):
                continue
            _, sub, built = git_call(words, k, True)
            if sub is None:
                continue
            if built or sub.lower() == "config" or sub not in KNOWN_GIT or re.search(r"[$`*?\[{]", sub):
                return True
    return False


def config_write_problem(cmd: str) -> str | None:
    """HARN-041 S6 (round 3, the coordinator's conservative rule): a `git config` call whose words name core.worktree,
    core.bare or core.hooksPath anywhere (a key, a value, after `=`; in any case) or the bare word `core` (a section
    argument) is refused unless its words after `config` are exactly a plain read: one positional and nothing else, or
    one exact read option or subcommand (CONFIG_READS) and the key. Any other option, known or not, makes it a write.
    A config edit (`edit`, -e or a short cluster holding e, a prefix of --edit) is refused too. Comments are not cut
    (round 5: a `#` inside a word is no comment); a word shaped like a redirection is kept as an operand (round 4: a quoted one is git's), so a read with one is no
    plain read."""
    if not re.search(r"(?i)config", cmd):
        return None
    budget_start(cmd)
    return config_write_scan(scan_text(cmd), 0)


def config_write_scan(text: str, depth: int) -> str | None:
    """config_write_problem over each segment, in both readings of its words (round 7: punctuation glued to the last
    word), and inside each word holding a blank (a script), to a depth of three. Each segment's first config call
    takes every word after it, so the scan stops there (round 7: linear)."""
    for segment in segments(text):
        for words in word_lists(segment):
            if why := config_write_words(words):
                return why
    return script_scan(text, depth, config_write_scan, CONFIG_WRITE_WHY)


# HARN-052 R8: a word that may be a git the shell builds: an expansion, or the last word of an unquoted substitution
BUILT_GIT_WORD = re.compile(r"[$`]|\)$")


def config_write_words(words: list[str]) -> str | None:
    """The first git config call in these words, which takes every word after it as its own (a later call's words
    included, toward refusing): its alias, edit, section and plain-read checks."""
    covered = 0
    for k, w in enumerate(words):
        rest = None
        if Path(OPENERS.sub("", w)).name == "git-config":  # (HARN-052 R2: git's own program for it, `$(git --exec-path)`)
            rest = words[k + 1:]
        elif k >= covered and not w.startswith("-") and BUILT_GIT_WORD.search(w):
            # (R2: a git the shell builds, `$G config …`; R8: also with git's own options before config, `"$G" -C .
            # config …`, `$G -P config …`, and an unquoted substitution whose last word closes it, `$(which git)
            # config …`, `$(command -v git) config …`, read as the words `$(which` `git)`; the words its options
            # took are not read again, so it stays linear)
            covered = git_sub_index(words, k)
            if covered < len(words) and words[covered] == "config":
                rest = words[covered + 1:]
        if rest is None:
            if not is_git_name(w):
                continue
            _, sub, _ = git_call(words, k, False)
            if sub != "config":
                continue
            rest = words[git_sub_index(words, k) + 1:]  # (R4: the subcommand's index, an option's `config` value skipped)
        # HARN-052 R2: words xargs or parallel hand it at run time, `echo core.fsmonitor | xargs -I{} git config {} …`
        if any(Path(OPENERS.sub("", x)).name in ("xargs", "parallel") for x in words[:k]):
            return PROGRAM_WHY.format(key="a key", detail=" (xargs or parallel hands git config its words at run time)")
        # (HARN-052 R2: and each word as bash expands a brace list in it, an empty reading dropped as bash drops it)
        braced_rest = [a for x in rest for a in ((brace_expanded(x) or [x]) if "{" in x and "}" in x else [x])
                       if a or not ("{" in x and "}" in x)]
        alias = next((j for j, x in enumerate(rest) if x.lower().startswith("alias.")), None)
        if alias is not None:  # round 6 (F5): an alias that hides config or init, or runs a script
            value = rest[alias].partition("=")[2] or " ".join(rest[alias + 1:alias + 2])
            if re.match(r"\s*(?:!|[$`])", value) or re.search(r"(?i)(?<![\w.-])(?:config|init)(?![\w.-])", value):
                return CONFIG_WRITE_WHY
        if rest[:1] == ["edit"] or any(
                re.fullmatch(r"-[A-Za-z]*e[A-Za-z]*", x) or
                (x.startswith("--") and len(x.partition("=")[0]) >= 3 and "--edit".startswith(x.partition("=")[0]))
                for x in rest):
            return CONFIG_WRITE_WHY
        if any(c in x.lower() for x in braced_rest for c in CONFIG_CORE) or any(x.lower() == "core" for x in braced_rest):
            plain = (len(rest) == 1 and not rest[0].startswith("-")) or \
                (len(rest) == 2 and rest[0] in CONFIG_READS and not rest[1].startswith("-"))
            if not plain:
                return CONFIG_WRITE_WHY
        # HARN-052 S1: a key git runs as a program, its value judged as that program; a section renamed into one
        if why := config_rename_problem(rest):
            return why
        reads = config_reads(rest)
        # (R2: a key the shell builds by a brace list or a glob, `git config {core.fsmonitor,} …`: each word's
        # brace readings as keys, and a glob in a key's place refused)
        if not reads and any(re.search(r"[*?\[\]]", r[0]) for r in config_positionals(rest) if r):
            return PROGRAM_WHY.format(key="a key", detail=" (the shell may expand a glob in it to another key)")
        if not reads and any("{" in x and "}" in x and len(alts := brace_expanded(x) or []) > 1 and
                             any(config_key(a) is not None for a in alts) for x in rest):
            return PROGRAM_WHY.format(key="a key", detail=" (the shell expands a brace list in it to other words)")
        for key, value in [] if reads else config_pairs(braced_rest):  # (R1: a read sets nothing)
            if key.lower().startswith("alias.") and ALIAS_BYPASS.search(value):
                return "QA-2: never bypass git hooks (an alias that skips them is the same bypass)"
            if (why := program_value_problem(key, value)) or \
                    (key.lower().startswith(("include.", "includeif.")) and (why := INCLUDE_WHY)):
                return why
            # (R5: and config_problem's push rules, for every git config call this reads: a `+` refspec or a mirror
            # remote, wherever git's word stands, `env -u git git config …`, `$G config …`, `git-config …`)
            if re.fullmatch(r"remote\..+\.push", key.lower()) and value.strip().startswith("+"):
                return "QA-2: no force-push (a `+` refspec is one)"
            if re.fullmatch(r"remote\..+\.mirror", key.lower()) and value.strip().lower() in ("true", "yes", "on", "1", ""):
                return "QA-2: no force-push (a mirror remote force-updates every ref)"
        return None  # round 7: the first call covered the rest of the words (linear)
    return None


# HARN-052 S2: git config's options that take a value, in the next word unless glued (`--file=x`, `-fx`); a long one
# abbreviated as git takes it (`--fil x`); and the subcommand forms of git 2.46 on (`git config set k v`)
CONFIG_VALUE_OPTIONS = ("--file", "--blob", "--type", "--default", "--comment", "--value")
CONFIG_SUBCOMMANDS = {"set", "unset", "get", "list", "edit", "rename-section", "remove-section"}


def config_positionals(rest: list[str]) -> list[list[str]]:
    """HARN-052 S2: the words of a git config call (after `config`) that are no option nor an option's value, as git's
    option parser reads them: -f/--file, --blob, --type, --default, --comment and --value take the next word unless
    glued, a short bundle ending in f takes it too (`-zf x`), a long option abbreviated as git takes it (`--fil x`), and
    `--` ends the options. With the subcommand forms, a reading without the subcommand too."""
    positional, j, ended = [], 0, False
    while j < len(rest):
        w = rest[j]
        if ended or not w.startswith("-") or w == "-":
            positional.append(w)
        elif w == "--":
            ended = True
        elif w.startswith("--"):
            name = w.partition("=")[0]
            if "=" not in w and len(name) > 2 and any(o.startswith(name) for o in CONFIG_VALUE_OPTIONS):
                j += 1
        elif w.endswith("f"):  # a short bundle whose last option is -f: its value is the next word
            j += 1
        j += 1
    readings = [positional]
    if positional[:1] and positional[0] in CONFIG_SUBCOMMANDS:
        readings.append(positional[1:])
    return readings


CONFIG_READ_OPTIONS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l", "--get-color",
                       "--get-colorbool"}


def config_reads(rest: list[str]) -> bool:
    """HARN-052 R3: a git config call that only reads: a read option among its options, before the first word that is
    no option nor an option's value (git stops reading options there, so `git config k v --get` sets k), or the `get`
    or `list` subcommand."""
    j = 0
    while j < len(rest):
        w = rest[j]
        if w == "--" or not w.startswith("-") or w == "-":
            return w in ("get", "list") and j == 0
        if w in CONFIG_READ_OPTIONS:
            return True
        name = w.partition("=")[0]
        if w.startswith("--") and "=" not in w and len(name) > 2 and any(o.startswith(name) for o in CONFIG_VALUE_OPTIONS):
            j += 1
        elif not w.startswith("--") and w.endswith("f"):
            j += 1
        j += 1
    return False


def config_pairs(rest: list[str]) -> list[tuple[str, str]]:
    """HARN-052 S2: the (key, value) pairs a git config call's words (after `config`) may set: the first two positionals
    of each reading of config_positionals, and every word git's grammar takes for a key with the word after it that is
    no option (an option this reading misses can't hide a key: `git config --file .git/config include.path x` read the
    file's name as the key on main)."""
    pairs = [(p[0], p[1] if len(p) > 1 else "") for p in config_positionals(rest) if p]
    plain = [w for w in rest if not w.startswith("-")]
    pairs += [(w, plain[i + 1] if i + 1 < len(plain) else "") for i, w in enumerate(plain) if config_key(w) is not None]
    return list(dict.fromkeys(pairs))


# HARN-052 S1: the config keys whose value git runs as a program (by its shell, or as a helper or a hook it names), in
# git's own case-insensitive spelling of section and name; a subsection may hold dots. A write of one is judged as the
# command it names (program_value_problem): `git config core.fsmonitor '<a command>'` ran it on every `git status`.
PROGRAM_KEYS = re.compile(
    r"core\.(?:fsmonitor|pager|editor|sshcommand|askpass|gitproxy|alternaterefscommand)|pager\..+|sequence\.editor|"
    r"diff\.external|diff\..+\.(?:textconv|command)|merge\..+\.driver|(?:merge|diff)tool\..+\.(?:cmd|path)|"
    r"filter\..+\.(?:clean|smudge|process)|credential\.(?:.+\.)?helper|gpg\.(?:.+\.)?program|gpg\.ssh\.defaultkeycommand|"
    r"sendemail\.(?:.+\.)?(?:sendmailcmd|smtpserver|tocmd|cccmd|headercmd)|remote\..+\.(?:uploadpack|receivepack|vcs)|"
    r"web\.browser|(?:browser|man)\..+\.(?:cmd|path)|man\.viewer|instaweb\.httpd|interactive\.difffilter|imap\.tunnel|"
    r"uploadpack\.packobjectshook|submodule\..+\.update|protocol\.(?:ext\.)?allow|"
    # (R2: archive's compressors, trailers' commands, gc's hook, git gui's tools)
    r"tar\..+\.command|trailer\..+\.(?:command|cmd)|gc\.recentobjectshook|guitool\..+\.cmd", re.I | re.S)
# HARN-052 S1: the sections that hold such keys (and the hooks path, includes and aliases): a section renamed into one
# of them from another turns its keys into keys git runs
PROGRAM_SECTIONS = {"core", "pager", "sequence", "diff", "merge", "mergetool", "difftool", "filter", "credential", "gpg",
                    "sendemail", "remote", "web", "browser", "man", "instaweb", "interactive", "imap", "uploadpack",
                    "submodule", "protocol", "include", "includeif", "alias", "tar", "trailer", "gc", "guitool"}
PROGRAM_WHY = ("QA-2: git runs the value of {key} as a program (on a later git status, log, diff, fetch …), so it is "
               "judged as that command, and the guard refuses it here{detail}; set it to a program the guard lets "
               "through, spelled out (no $…, `…` or glob)")
PROTOCOL_WHY = ("QA-2: the ext transport runs a command a remote's URL names; turning it on ({key}) is the person's "
                "call")
_PROGRAM_NEST = [0]
# (R3: and an interpreter or a program named with its version, and the programs that run a script from their input)
STDIN_PROGRAMS = re.compile(r"(?:python|pypy|perl|ruby|php|node|nodejs|deno|tclsh|wish|lua|luajit|julia|Rscript|R|"
                            r"pwsh|powershell|expect|m4|ex|ed|dc|bc|make|gmake|gdb|lldb|sqlite3|psql|mysql|emacs|"
                            r"sudo|su|doas|runuser|osascript|busybox|toybox|guile|racket|sbcl|ocaml|swift|scala|"
                            r"groovy|kotlin|jshell|erl|escript|elixir|iex|ghci|runghc|gawk|awk)[0-9.]*")
# HARN-052 R5: emacs's names, and its options that run code (a batch or a script, a file loaded, an expression)
EMACS_NAME = re.compile(r"emacs[0-9.]*(?:-nox|-gtk|-lucid|-x11|-pgtk)?|emacsclient")
EMACS_RUNS = re.compile(r"-(?:e|-?batch|-?script.*|l.*|-load.*|-?eval.*|f.*|-funcall.*|x|-?execute.*)")
RUNS_STDIN = {"xargs", "parallel", "eval", "source", ".", "env", "awk", "gawk", "mawk", "nawk", "sed", "perl",
              "ruby", "node", "php", "tclsh", "lua", "osascript", "at", "batch", "crontab", "watch", "script"}


def program_value_problem(key: str, value: str, from_env: bool = False) -> str | None:
    """HARN-052 S1: why a config write of `key` to `value` is refused, when git runs that key's value as a program
    (PROGRAM_KEYS): a value from the environment (--config-env), a substitution, a variable or a glob, or a command
    bash_problem refuses on a line of its own (a credential helper's or a submodule update's `!command` read past its
    `!`); the ext transport turned on. A value of no such key, or an empty one (a read, an unset), says nothing."""
    name = key.strip().lower()
    if not PROGRAM_KEYS.fullmatch(name):
        return None
    if from_env:
        return PROGRAM_WHY.format(key=name, detail=" (its value comes from the environment, which the guard can't read)")
    if name.startswith("protocol."):
        return None if value.strip().lower() in ("never", "") else PROTOCOL_WHY.format(key=name)
    if not value.strip():
        return None
    if name.startswith("submodule."):
        if not value.lstrip().startswith("!"):
            return None  # checkout, rebase, merge, none: no command
        value = value.lstrip()[1:]
    elif name.startswith("credential.") and value.lstrip().startswith("!"):
        value = value.lstrip()[1:]
    if re.search(r"[$`*?\[\x00]", value):
        return PROGRAM_WHY.format(key=name, detail=" (it holds a substitution, a variable or a glob)")
    try:
        words = shlex.split(value, posix=True)
    except ValueError:
        return PROGRAM_WHY.format(key=name, detail=" (its quotes don't close)")
    # (R2: git feeds the program its output or a file's content, which the line may choose: a shell, xargs or an
    # interpreter reading it runs it, `core.pager sh`; and git hands it words the guard doesn't see: a path for a
    # placeholder, `filter.x.clean 'rm -f %f'`, but git-lfs's and git's own; an option's value names what it writes,
    # `credential.helper 'store --file=.claude/settings.json'`)
    names = [Path(w).name for w in words]
    # (R5: emacs named first opens what git hands it, as vi does; only its batch, script, load, eval and funcall
    # options run code: `core.editor emacs` is an everyday value)
    emacs = bool(names[:1]) and EMACS_NAME.fullmatch(names[0]) is not None and \
        not any(EMACS_RUNS.fullmatch(w) for w in words[1:])
    if any((n in SCRIPT_SHELLS or n in RUNS_STDIN or INTERPRETERS.fullmatch(n) or STDIN_PROGRAMS.fullmatch(n)) and
           not (emacs and i == 0) for i, n in enumerate(names)) or \
            (names[:1] and names[0] in ("vi", "vim", "nvim", "view") and
             any(re.fullmatch(r"-[a-zA-Z]*[es][a-zA-Z]*|-S|--script.*", w) for w in words[1:])):
        return PROGRAM_WHY.format(key=name, detail=" (it runs a shell, xargs or an interpreter on what git feeds it)")
    # (R5: a command that runs its arguments as a command (EXEC_WRAPPERS, PLAIN_RUNNERS: nice, nohup, timeout, setsid,
    # stdbuf …) or one of assignments only: git hands the value words the guard doesn't see, a changed file's path to
    # diff.external, the message file to the editor, and these run them, `diff.external nice` ran a script the line
    # wrote; env is RUNS_STDIN's)
    for seg in segments(value):
        try:
            sw = shlex.split(seg, posix=True)
        except ValueError:
            sw = seg.split()
        j = 0
        while j < len(sw) and ASSIGNMENT.fullmatch(sw[j]):
            j += 1
        if sw and (j == len(sw) or Path(sw[j]).name in (EXEC_WRAPPERS | PLAIN_RUNNERS) - {"!"}):
            return PROGRAM_WHY.format(key=name, detail=" (it runs the words git hands it as a command)")
    if re.search(r"%[A-Za-z]", value) and not placeholder_program(name, words):
        return PROGRAM_WHY.format(key=name, detail=" (git puts a path the guard doesn't see in its placeholders)")
    for w in words:
        for t in (w, w.partition("=")[2]):
            if t and (protected_why(t) or harness_hit(t) or claude_settings(t) or
                      harness_rel(t).split("/")[0] in (".keelokit", ".githooks", ".claude", ".git")):
                return PROGRAM_WHY.format(key=name, detail=f" (it names {t}, which git's program may write)")
    if _PROGRAM_NEST[0] >= 2:
        return PROGRAM_WHY.format(key=name, detail=" (nested too deep to read)")
    _PROGRAM_NEST[0] += 1
    try:
        why = bash_problem(value, [], 1)
    finally:
        _PROGRAM_NEST[0] -= 1
    return PROGRAM_WHY.format(key=name, detail=f": {why}") if why else None


LFS_FILTERS = {"clean", "smudge", "filter-process"}


def placeholder_program(key: str, words: list[str]) -> bool:
    """HARN-052 R6: a program value whose placeholders (%f, %A, %P …) git fills with a path the guard doesn't see, and
    that only reads it: git-lfs's or git-crypt's filters (`git-lfs clean -- %f`, `git lfs smudge -- %f`), and git's
    merge-file as a merge driver (`git merge-file %A %O %B`). Any other git subcommand may write the path it is handed
    (`filter.x.clean 'git rm %f'`, `git diff --output=%f`, `git bundle create %f HEAD` rewrote the harness)."""
    names = [Path(w).name for w in words[:3]]
    if names[:1] in (["git-lfs"], ["git-crypt"]):
        return names[1:2] != [] and names[1] in LFS_FILTERS
    if names[:2] == ["git", "lfs"]:
        return names[2:3] != [] and names[2] in LFS_FILTERS
    return names[:2] == ["git", "merge-file"] and re.fullmatch(r"merge\..+\.driver", key, re.S) is not None


def config_rename_problem(rest: list[str]) -> str | None:
    """HARN-052 S1: a git config call that renames a section (`--rename-section`, abbreviated as git takes it, or the
    `rename-section` subcommand) into one of PROGRAM_SECTIONS from another section: its keys become keys git runs
    (`x.fsmonitor` renamed into core), unread when they were written."""
    if not any(w == "rename-section" or w.startswith("--ren") and "--rename-section".startswith(w.partition("=")[0])
               for w in rest):
        return None
    sections = {w.split(".", 1)[0].lower() for w in rest if not w.startswith("-") and w != "rename-section"}
    if sections & PROGRAM_SECTIONS and len(sections) > 1:
        return PROGRAM_WHY.format(key="a section renamed into " + "/".join(sorted(sections & PROGRAM_SECTIONS)),
                                  detail=" (its keys were written under another name)")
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


# Claude Code's settings files (HARN-034): the project's and the user's, in any case (a case-insensitive disk reads
# `.Claude/Settings.json` as the same file), and the managed file with its drop-ins, wherever they are.
SETTINGS_FILE = re.compile(r"(?i)(?:^|/)(?:\.claude/settings(?:\.local)?\.json|managed-settings\.json"
                           r"|managed-settings\.d/[^/]+\.json)$")
SETTINGS_NAMES = {"settings.json", "settings.local.json"}
MANAGED_DIRS = ("/etc/claude-code", "/Library/Application Support/ClaudeCode", "C:/Program Files/ClaudeCode")
CONFIG_DIR_FORMS = re.compile(r"^(?:\$CLAUDE_CONFIG_DIR|\$\{CLAUDE_CONFIG_DIR\})(?=/|$)")
SETTINGS_WHY = ("QA-2: Claude Code's settings decide whether Keelokit's hooks and plugin run; turning them off is the "
                "person's call")


def settings_word(word: str) -> str:
    """A path as the guard reads it for the settings (HARN-034): $PWD, ~ and $HOME expanded (expand_word),
    CLAUDE_CONFIG_DIR as written in the command, a backslash read as a separator (Windows)."""
    w = expand_word(word.lstrip(">")).replace("\\", "/")
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        w = CONFIG_DIR_FORMS.sub(lambda m: os.environ["CLAUDE_CONFIG_DIR"], w)
    return w


def full_path(word: str) -> str:
    w = settings_word(word)
    return posixpath.normpath(w if posixpath.isabs(w) else posixpath.join(ROOT.as_posix(), w))


def fold(text: str) -> str:
    """Case folding as a case-insensitive disk does it (`ſ` is `s`), not only lower case."""
    return text.casefold()


def known_settings() -> list[Path]:
    """The settings files Claude Code reads by a path of their own: the project's, the user's, and the ones in the
    directory CLAUDE_CONFIG_DIR names (HARN-034)."""
    return [d / name for d in user_settings_dirs() for name in sorted(SETTINGS_NAMES)]


@functools.lru_cache(maxsize=4)
def known_forms(config_dir: str, home: str) -> tuple[list[Path], set[str], set[str]]:
    """known_settings, by name and resolved, case-folded: once per hook run (round 3: resolved again for every word,
    a long command ran far slower than main)."""
    known = known_settings()
    return known, {fold(posixpath.normpath(k.as_posix())) for k in known}, {fold(k.resolve().as_posix()) for k in known}


def user_settings_dirs() -> list[Path]:
    home = Path(os.path.expanduser("~"))
    return [ROOT / ".claude", home / ".claude"] + ([Path(os.environ["CLAUDE_CONFIG_DIR"])]
                                                  if os.environ.get("CLAUDE_CONFIG_DIR") else [])


def lands_as_settings(directory: str, pattern: str) -> bool:
    """A file of this name (or glob) in a settings directory is one Claude Code reads: a settings name, the managed
    file's, or any `.json` drop-in in managed-settings.d."""
    pattern = fold(pattern)
    names = SETTINGS_NAMES | {"managed-settings.json"}
    if fold(posixpath.basename(directory)) == "managed-settings.d":
        return pattern.endswith(".json") or any(c in pattern for c in WILDCARDS)
    return any(fnmatch.fnmatchcase(n, pattern) for n in names)


@per_call
def claude_settings(target: str) -> bool:
    """Claude Code's settings by the name given, in any case, or a glob over their names, or by what it reaches
    through a link (round 9 of HARN-032: a directory link to .claude, or a link to the file, gave the settings another
    name; HARN-034: a case variant, the managed files, CLAUDE_CONFIG_DIR's, a glob)."""
    word = settings_word(target)
    if not word:
        return False
    if re.match(r"-{0,2}[A-Za-z][\w-]*=.", word) and claude_settings(word.split("=", 1)[1]):
        return True  # an option's value: `of=.claude/settings.json` (round 2)
    if SETTINGS_FILE.search(fold(posixpath.normpath(word))):
        return True
    try:
        full = full_path(target)
        parent, base = posixpath.split(full)
        if any(c in base for c in WILDCARDS) and settings_dir(parent, True) and lands_as_settings(parent, base):
            return True
        known, named, resolved = known_forms(os.environ.get("CLAUDE_CONFIG_DIR", ""), os.path.expanduser("~"))
        if fold(full) in named:
            return True
        real = Path(full).resolve()
        if SETTINGS_FILE.search(fold(real.as_posix())) or fold(real.as_posix()) in resolved:
            return True
        if real.is_file():
            for k in known:
                if k.is_file() and os.path.samefile(real, k):
                    return True
    except (OSError, RuntimeError, ValueError):
        return False
    return False


@per_call
def claude_dir(word: str, moved: bool = False) -> bool:
    """The word names the project's `.claude` directory as a whole, in any case, as a glob the shell expands to it or
    through a link; once the shell may be elsewhere (moved), any `.claude` (HARN-034; round 1: another project's,
    named with no `cd` on the line, is not the project's)."""
    w = settings_word(word)
    if not w:
        return False
    full = full_path(word)
    parent, base = posixpath.split(full)
    base = fold(base)
    named = base == ".claude" or (any(c in base for c in WILDCARDS) and base[:1] in (".", "[")
                                   and fnmatch.fnmatchcase(".claude", base))
    if named and (moved or fold(parent) == fold(posixpath.normpath(ROOT.as_posix()))):
        return True
    try:
        target = (ROOT / ".claude").resolve()
        if named and fold(Path(parent).resolve().as_posix()) == fold(target.parent.as_posix()):
            return True
        real = Path(full).resolve()
        return real == target or (real.exists() and target.exists() and os.path.samefile(real, target))
    except (OSError, RuntimeError, ValueError):
        return False


@per_call
def settings_dir(word: str, moved: bool = False) -> bool:
    """A directory whose files Claude Code reads as settings: the project's `.claude` (claude_dir), the user's and
    CLAUDE_CONFIG_DIR's, a managed-settings.d, and the managed file's own directory (HARN-034, round 1)."""
    if claude_dir(word, moved):
        return True
    full = fold(full_path(word))
    dirs = [d for d in user_settings_dirs()[1:]] + [Path(d) for d in MANAGED_DIRS]
    return fold(posixpath.basename(full)) == "managed-settings.d" or \
        full in {fold(posixpath.normpath(d.as_posix())) for d in dirs}


SETTINGS_REMOVERS = {"rm", "rmdir", "unlink", "shred", "trash", "trash-put", "srm", "grm", "grmdir", "gunlink",
                     "gshred"}
SETTINGS_WRITERS = {"cp", "mv", "install", "ln", "link", "rsync", "scp", "ditto", "gcp", "gmv", "gln", "ginstall"}
CLAUDE_MENTION = re.compile(r"\.claude(?![\w.-])")
SETTINGS_BARE = SETTINGS_NAMES | {"managed-settings.json"}


def option_values(word: str) -> list[str]:
    """The paths a word may give: itself, an option's value after `=`, and a short option's attached value (`-t.claude`,
    `-rt/dir`), whichever letter takes it."""
    values = [word]
    if word.startswith("-"):
        if "=" in word:
            values.append(word.split("=", 1)[1])
        if not word.startswith("--"):
            values += [word[k:] for k in range(2, min(len(word), 12))]
    return [v for v in values if v]


@per_call
def mentions_settings(word: str, moved: bool) -> bool:
    """A word that mentions a `.claude` anywhere (any case, an option's value included), or gives a settings file or
    a settings directory (round 5: a conservative token rule, no option parsing)."""
    w = settings_word(word)
    if CLAUDE_MENTION.search(fold(w)):
        return True
    return any(claude_settings(v) or settings_dir(v, moved) for v in option_values(w))


def bare_settings_name(word: str) -> bool:
    """After a move of the shell: a word that may give a settings file on its own, joined to shell characters (`)`,
    an attached redirect) or as an option's value (`of=`), its name starting like one (round 6: a backup suffix can
    complete it)."""
    for part in re.split(r"[()<>;&|`{}]", settings_word(word)):
        for v in option_values(part) + ([part.split("=", 1)[1]] if "=" in part else []):
            name = fold(posixpath.basename(posixpath.normpath(v)))
            if name.startswith(("settings", "managed-settings")):
                return True
    return False


CONTENTS = re.compile(r"(?:^|/)\.\.?/*$")  # `dir/.`, `dir/.//`, `dir/..`: a directory's contents


def contents_into_home(head: str, args: list[str], away: bool, changed: bool) -> bool:
    """A copy of a directory's contents (`dir/.`, `dir/..`, rsync's `dir/`, -T, ditto) or an rsync --delete into the
    project's root or the home, where a `.claude` is read: refused once the shell may be elsewhere (away), when an
    earlier command of the line may have changed the source (changed), or unless every source is an existing
    directory with no `.claude` now. The root counts as the destination only after the first operand or as an
    option's value (round 6: a copy from the root, a deploy, is none into it)."""
    plain = [a for a in args if not a.startswith("-")]
    deletes = head == "rsync" and any(a.startswith("--del") for a in args)
    contents = head == "ditto" or any(CONTENTS.search(a) for a in plain) or \
        (head == "rsync" and any(a.endswith("/") for a in plain)) or \
        any(re.fullmatch(r"-[a-zA-Z]*T[a-zA-Z]*", a) or a.startswith("--no-t") for a in args)
    if not (contents or deletes):
        return False
    if away:
        return True
    roots = {os.path.realpath(ROOT), os.path.realpath(os.path.expanduser("~"))}

    def is_root(v: str) -> bool:
        try:
            return ":" not in v and os.path.realpath(full_path(v)) in roots  # host:path is remote
        except (OSError, ValueError):
            return False
    into = any(is_root(a) for a in plain[1:]) or \
        any(is_root(v) for a in args if a.startswith("-") for v in option_values(a)[1:]) or \
        any((args[i] == "-t" or (args[i].startswith("--t") and "=" not in args[i])) and is_root(args[i + 1])
            for i in range(len(args) - 1))
    if not into:
        return False
    return deletes or changed or not all(
        os.path.isdir(full_path(a)) and not os.path.lexists(posixpath.join(full_path(a), ".claude"))
        for a in plain if not is_root(a))


def parse_spec(spec: str) -> tuple[str, bool, bool, bool]:
    """(pattern, top, exclude, unknown) of a git pathspec's magic, long (`:(top,exclude)x`) or short (`:/!:x`, the
    signs `/`, `!`, `^` and an optional `:` after them; round 2)."""
    if not spec.startswith(":"):
        return spec, False, False, False
    if spec.startswith(":("):
        end = spec.find(")")
        if end < 0:
            return spec, False, False, True
        words = [w.strip().split(":")[0] for w in spec[2:end].split(",")]
        unknown = any(w not in ("top", "glob", "icase", "literal", "exclude", "") for w in words)
        return spec[end + 1:], "top" in words, "exclude" in words, unknown
    i = 1
    while i < len(spec) and spec[i] in "/!^":
        i += 1
    magic = spec[1:i]
    i += 1 if spec[i:i + 1] == ":" else 0
    return spec[i:], "/" in magic, "!" in magic or "^" in magic, False


def excludes(spec: str) -> bool:
    return parse_spec(spec)[2]


def covers_settings(spec: str, base: str, moved: bool, whole: bool = True) -> bool:
    """A git pathspec, read from `base`, that takes in `.claude` or its settings: the root or `.claude` itself, a glob
    matching them, a magic or expanded one the guard can't read; once the shell may be elsewhere, any `.` or `..`.
    An exclusion takes in nothing itself (git_restores_settings reads a list of exclusions alone as the tree).
    whole=False: the whole tree itself doesn't count (`git clean .` is a whole-tree operation, a residual)."""
    spec, top, _, unknown = parse_spec(spec)
    if unknown:
        return True
    base = ROOT.as_posix() if top else base
    if any(c in spec for c in "$`") or spec.startswith("~"):
        return True
    full = posixpath.normpath(spec if posixpath.isabs(spec) else posixpath.join(base, spec or "."))
    rel = posixpath.relpath(full, posixpath.normpath(ROOT.as_posix()))
    if not whole and rel == ".":
        return False
    if moved and posixpath.basename(posixpath.normpath(spec or ".")) in (".", ".."):
        return True
    if rel == "." or rel.startswith("../") or rel == ".." or claude_dir(full) or claude_settings(full):
        return True
    rel = fold(rel)
    return any(c in rel for c in WILDCARDS) and any(
        fnmatch.fnmatchcase(t, rel) for t in (".claude", ".claude/settings.json", ".claude/settings.local.json"))


def git_restores_settings(args: list[str], moved: bool, elsewhere: bool = False,
                          keep: frozenset[str] = frozenset()) -> bool:
    """A git command that writes or removes `.claude` or its settings: a work-tree writer naming them, a checkout or
    restore from another commit whose pathspecs cover them (a list of exclusions alone is the whole tree; pathspecs
    read from a file can't be checked), rm or stash pathspecs that cover them, any `git clean` that can remove ignored
    files, names them or runs from anywhere but the root (round 5: token rules, no dry run read), and, once the line
    moved the shell, a settings file named on its own."""
    rest, base, away = list(args), ROOT.as_posix(), elsewhere or moved
    if any("{" in w for w in rest[:1]):
        return True  # a brace where git names its subcommand (round 11)
    i, n = 0, len(rest)  # an index, not a shrinking copy: a line of many options stays linear (ESC-279)
    while i < n and (rest[i].startswith("-") or past_redirect(rest, i, braces=True, pieces=True)):
        if not rest[i].startswith("-"):  # (round 4: a `{name}` one too, `git --no-pager {v}>f clean -fdx`)
            i = past_redirect(rest, i, braces=True, pieces=True)  # HARN-049: `git <f checkout …`
            continue
        w = rest[i]
        if "{" in w or (w in GIT_OPTION_TAKES and n - i > 1 and "{" in rest[i + 1]) or \
                (n - i > 1 and w in GIT_OPTION_TAKES and n - i > 2 and "{" in rest[i + 2]):
            return True
        if w == "-C" and n - i > 1:
            base = posixpath.normpath(posixpath.join(base, expand_word(rest[i + 1])))
        # Config before the subcommand can change what clean ignores (round 6), as -C or a work tree moves it.
        away = away or w in ("-C", "--work-tree", "--git-dir", "-c", "--config-env") or \
            w.startswith(("--work-tree=", "--git-dir=", "--config-env=", "-c"))
        i += 2 if w in GIT_OPTION_TAKES else 1
    rest = rest[i:]
    if not rest:
        return False
    sub, tail = rest[0], rest[1:]
    if sub not in GIT_WRITES | {"checkout-index", "clean"}:
        return False
    if moved and any(bare_settings_name(w) for w in tail):
        return True
    if sub == "clean" and (away or any(w.startswith("-") and not w.startswith("--") and ("x" in w or "X" in w)
                                       for w in tail) or any("!" in w for w in tail)  # `-e '!…'` un-ignores
                           or any(mentions_settings(w, moved) for w in tail)):
        return True

    def at(w: str) -> str:  # a path as git reads it, from where `-C` put it (round 3)
        word = settings_word(w)
        return w if posixpath.isabs(word) or w.startswith(("~", "$", ":")) else posixpath.join(base, w)
    if any(claude_dir(at(w), moved) or claude_settings(at(w)) for w in tail if not w.startswith("-")):
        return True
    # (HARN-051 R3 fix: and the path a pathspec with magic names from the top, `:/.claude`, `:(top).claude`; on main
    # too: a checkout from the index restored .claude unread)
    if any(claude_dir(p, moved) or claude_settings(p) for w in tail if w.startswith(":") and
           (p := pathspec_from_top(w)) not in (None, ".") and not w.startswith((":!", ":^", ":(exclude"))):
        return True
    # HARN-051: a redirection and its target are no pathspec (bash takes them out of git's words: `git rm x
    # 2>/dev/null` named /dev/null, outside the root, as one); a target naming the settings was refused just above
    # (R8 fix: but a quoted or escaped one, quoted_ops, is a pathspec with the word after it: `git rm -r
    # --ignore-unmatch '2>' '*.json'` removed Claude's settings)
    tail = plain_redirects_out(tail, keep)
    from_file = any(w.startswith("--pathspec-from-file") for w in tail)
    if sub in ("clean", "rm", "stash"):  # what they remove or put back, by pathspec (rounds 2 and 3); with none, or
        specs = []                     # the whole tree, a residual
        words = tail[tail.index("--") + 1:] if sub == "stash" and "--" in tail else tail
        for w in words:  # an option's value is read as a pathspec too (round 8: no value-skip a piece can flip)
            if not w.startswith("-") and not (sub == "stash" and w in ("push", "save")):
                specs.append(w)
        if sub == "stash" and "--" not in tail and tail[:1] != ["push"]:
            return False
        # HARN-051 R1 fix: a `git rm` with no pathspec removes the whole tree from where git runs; once the shell
        # moved (cd, pushd, env -C), that directory may be .claude (`cd .claude && git rm -r`: it removed
        # settings.json and settings.local.json), and the guard can't tell it from any other, so it is refused. (A
        # redirection HARN-049 takes out is no pathspec, so the redirect form reached here with no spec too.)
        if sub == "rm" and moved and not specs:
            return True
        return from_file or any(covers_settings(spec, base, moved, whole=False) for spec in specs if not excludes(spec))
    if sub == "checkout" and not any(w in ("-b", "-B", "--orphan") for w in tail):
        if "--" in tail:
            k = tail.index("--")
            source = any(not w.startswith("-") for w in tail[:k])
            specs = tail[k + 1:]
        else:
            plain = [w for i, w in enumerate(tail) if not w.startswith("-") and tail[i - 1:i] != ["--pathspec-from-file"]]
            source, specs = len(plain) >= 2 or (from_file and bool(plain)), plain[1:]
    elif sub == "restore":
        source, specs, i = False, [], 0
        while i < len(tail):
            w = tail[i]
            name = w.split("=", 1)[0]
            if w == "-s" or (len(name) >= 4 and "--source".startswith(name) and "=" not in w):  # `--so`: git's abbreviation
                source, i = True, i + 2
                continue
            if (len(name) >= 4 and "--source".startswith(name)) or \
                    (not w.startswith("--") and re.fullmatch(r"-[a-zA-Z]*s\S*", w)):
                source = True
            elif not w.startswith("-") or w == "--":
                specs += [] if w == "--" else [w]
            i += 1
    else:
        return False
    if not source:
        return False
    if from_file or (specs and all(excludes(s) for s in specs)):
        return True
    return any(covers_settings(spec, base, moved) for spec in specs if not excludes(spec))


EXPANSION = re.compile(r"\$\{[^}]*\}|\$\([^)]*\)")  # kept whole by the pieces (round 8)
BRACE_CAP = 64


PIECE_TOKEN = re.compile(r"\$\{[^}]*\}|\$\([^)]*\)|`[^`]*`|[()<>;&|`{}]|[^()<>;&|`{}$]+|\$")
# A positional or special parameter is one character (`$9aude` is `$9` then `aude`; round 10).
STRIPPED = re.compile(r"\$\{[^}]*\}|\$\([^)]*\)|`[^`]*`|\$(?:[A-Za-z_]\w*|\d|[@*#?$!-])")


def with_pieces(words: list[str]) -> list[str]:
    """The words, each followed by its pieces when a shell character is glued to it (round 7: a subshell's `)` or a
    redirection made `.)` or `.claude>/dev/null` of the last word), and by itself with its expansions emptied
    (round 9: `${X}.claude` is `.claude` when X is empty). Words are only added, never dropped: every rule refuses on
    more words, never less. A word holding a blank is another command's argument. `${…}` and `$(…)` stay whole within
    a piece, and a pathspec's long magic (`:(top)x`) is split only after it (round 8)."""
    out = []
    for w in words:
        out.append(w)
        if any(c.isspace() for c in w):
            continue
        magic = ""
        if w.startswith(":(") and ")" in w:
            magic, w = w[:w.index(")") + 1], w[w.index(")") + 1:]
        pieces, cur = [], ""
        for m in PIECE_TOKEN.finditer(w):
            tok = m.group(0)
            if len(tok) == 1 and tok in "()<>;&|`{}":
                if cur:
                    pieces.append(cur)
                cur = ""
            else:
                cur += tok
        if cur:
            pieces.append(cur)
        if magic:
            out += [magic + (pieces[0] if pieces else "")] + pieces[1:]
        elif pieces != [OPENERS.sub("", w)]:
            out += pieces
        out += [e for p in pieces if (e := STRIPPED.sub("", p)) != p and e]
    return out


def brace_expanded(word: str, cap: int = BRACE_CAP) -> list[str] | None:
    """The words bash makes of `{a,b}` and `{x..y}` (round 8), or None past the cap. `${` is no brace expansion."""
    m = None
    for found in re.finditer(r"(?<!\$)\{([^{}]*)\}", word):
        body = found.group(1)
        if "," in body or re.fullmatch(r"-?\w+\.\.-?\w+(?:\.\.-?\d+)?", body):
            m = found
            break
    if m is None:
        return [word]
    body = m.group(1)
    if "," in body:
        alts = body.split(",")
    else:
        lo, hi = body.split("..")[:2]
        if lo.lstrip("-").isdigit() and hi.lstrip("-").isdigit():
            a, b = int(lo), int(hi)
            if abs(b - a) > cap:
                return None
            alts = [str(i) for i in (range(a, b + 1) if a <= b else range(a, b - 1, -1))]
        elif len(lo) == 1 and len(hi) == 1:
            a, b = ord(lo), ord(hi)
            if abs(b - a) > cap:
                return None
            alts = [chr(i) for i in (range(a, b + 1) if a <= b else range(a, b - 1, -1))]
        else:
            return [word]
    out = []
    for alt in alts:
        more = brace_expanded(word[:m.start()] + alt + word[m.end():], cap)
        if more is None or len(out) + len(more) > cap:
            return None
        out += more
    return out


COMMAND_RUNNERS = {"sudo", "doas", "env", "nice", "nohup", "time", "exec", "command", "builtin", "timeout", "gtimeout",
                   "stdbuf", "ionice", "setsid", "flock", "taskset", "chronic", "unbuffer", "busybox", "coreutils",
                   "toybox", "xargs", "gio", "strace", "ltrace", "chrt", "unshare", "watch", "systemd-run", "nsenter",
                   "firejail", "fakeroot", "proot", "valgrind", "sg"}


def shell_words(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def raw_words(segment: str) -> list[str]:
    """The segment's words with their quotes kept (where bash's `$'…'` is can still be seen)."""
    words, cur, quote, i = [], "", "", 0  # split at blanks outside quotes; quotes and escapes kept as written
    while i < len(segment):
        c = segment[i]
        if c == "\\" and quote != "'":
            cur += segment[i:i + 2]
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c.isspace():
            if cur:
                words.append(cur)
            cur, i = "", i + 1
            continue
        cur += c
        i += 1
    return [*words, cur] if cur else words


def has_ansi(word: str) -> bool:
    """The word holds bash's `$'…'` or `$"…"` outside other quotes (`m$'v'`; not the `$` closing `'fix$'`)."""
    quote, i = "", 0
    while i < len(word):
        c = word[i]
        if c == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c == "$" and word[i + 1:i + 2] in ("'", '"'):
            return True
        elif c in "'\"":
            quote = c
        i += 1
    return False


def ansi_c_command(segment: str) -> bool:
    """Bash's `$'…'` or `$"…"` anywhere in a command word (rounds 10 and 11, the coordinator's tightening): the
    first word after assignments, reserved words and openers, any word after a command runner, git's options and
    subcommand. What such a word runs can't be read."""
    raw = raw_words(segment)

    def plain_name(w: str) -> str:
        return Path(OPENERS.sub("", w).strip("'\"")).name

    def git_slot(rest: list[str]) -> bool:
        i = 0
        while i < len(rest) and (rest[i].startswith("-") or has_ansi(rest[i]) or "{" in rest[i] or
                                 past_redirect(rest, i)):
            if (j := past_redirect(rest, i)) and not rest[i].startswith("-") and not has_ansi(rest[i]):
                i = j  # HARN-049
                continue
            if has_ansi(rest[i]) or (rest[i] in GIT_OPTION_TAKES and i + 1 < len(rest) and has_ansi(rest[i + 1])):
                return True
            i += 2 if rest[i] in GIT_OPTION_TAKES else 1
        return i < len(rest) and has_ansi(rest[i])
    at_command, seen_runner = True, False
    for i, w in enumerate(raw):
        bare = OPENERS.sub("", w)
        if at_command and (bare == "" or bare in LEADING or bare == "coproc" or
                           re.fullmatch(r"[A-Za-z_]\w*\+?=.*", bare, re.S)):
            continue
        if (at_command or seen_runner) and has_ansi(w):
            return True
        at_command = False
        name = plain_name(w)
        if name == "git" and git_slot(raw[i + 1:]):
            return True
        seen_runner = seen_runner or name in COMMAND_RUNNERS
    return False


ALIAS_SAFE = {"commit"}  # what HARN-001's tests set inline: subcommands that write no work tree or settings


def raw_tokens(segment: str) -> list[str] | None:
    """The segment's words as written, quotes and escapes kept, split at blanks outside quotes; None when a quote is
    left open."""
    out, cur, quote, i = [], "", "", 0
    while i < len(segment):
        c = segment[i]
        if c == "\\" and quote != "'" and i + 1 < len(segment):
            cur += segment[i:i + 2]
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c in " \t\n":  # bash's blanks only (round 23: Python's isspace split words bash keeps whole)
            if cur:
                out.append(cur)
            cur = ""
            i += 1
            continue
        cur += c
        i += 1
    if quote:
        return None
    return [*out, cur] if cur else out


# Keys whose value can't change what runs or writes: the only ones that may take a variable ("$NAME") inline, as
# HARN-032's tests set them (the coordinator's call).
VARIABLE_KEYS = {"user.name", "user.email"}
VARIABLE = r'"\$[A-Za-z_][A-Za-z0-9_]*"'


def subcommand_c(words: list[str], k: int) -> bool:
    """HARN-051: the `-c` at words[k] is `git switch -c` or `git branch -c` (create, copy), spelled plainly right after
    a plain git and its subcommand: that subcommand's flag, no inline config."""
    return words[k] == "-c" and k >= 2 and words[k - 1] in ("switch", "branch") and words[k - 2] == "git"


def inline_config_unplain(segment: str, words: list[str]) -> bool:
    """A segment setting git config inline (`-c`, `--config-env`, git's config environment) that isn't plain: a
    redirection, an expansion, an escape other than an escaped blank, a glob, a brace or a comment anywhere in it, or a
    setting whose key isn't letter-first and quote-free or whose value is quoted other than whole in one pair of
    matching quotes holding neither quote. Rounds 20 and 21 found the shell's own reading around `-c` hiding the key,
    so such a line is refused whole rather than read (the coordinator's call); it covers every config key, not only an
    alias. Plain inline config, as HARN-001's tests set it (`alias.c='commit'` included), passes, and so does a
    variable that is the whole value of a key in VARIABLE_KEYS, as HARN-032's do."""
    raw = raw_tokens(segment)
    config = any((w.startswith(("-c", "--config-env")) and not subcommand_c(ws, k)) or
                 re.match(r"(?i)GIT_CONFIG_\w*=", w)
                 for ws in (words, raw or []) for k, w in enumerate(ws)) or \
        bool(re.search(r"(?i)GIT_CONFIG_\w*=", segment))
    if not config:
        return False
    if raw is None or re.search(r"[^\S \t\n]|[\x00-\x08\x0b-\x1f\x7f]", segment):
        return True  # round 23: a blank or control character bash doesn't split at, which a reader may
    keys = {m.group(1): m.group(2).lower() for w in raw if (m := re.fullmatch(r"GIT_CONFIG_KEY_(\d+)=([A-Za-z][\w.-]*)", w))}
    counted = any(re.match(r"(?i)GIT_CONFIG_(?:COUNT|KEY_)", w) for w in raw)
    settings: set[int] = set()  # a set: a line of many settings stays linear (ESC-279)
    for k, w in enumerate(raw):
        if re.search(r"['\"\\]", w) and re.sub(r"['\"\\]", "", w).startswith(("-c", "--config-env")):
            return True  # a quoted or escaped `-c`: what follows isn't read as its setting here
        if w in ("-c", "--config-env"):
            settings.add(k + 1)
    for k, w in enumerate(raw):
        variable = False
        if k in settings or (w.startswith(("-c", "--config-env")) and w not in ("-c", "--config-env")):
            setting = w if k in settings else w[len("--config-env"):].removeprefix("=") if w.startswith(
                "--config-env") else w[2:]
            key, _, value = setting.partition("=")
            if not re.fullmatch(r"[A-Za-z][^'\"\\$`]*", key):
                return True
            variable = key.lower() in VARIABLE_KEYS and bool(re.fullmatch(VARIABLE, value)) and \
                not w.startswith("--config-env") and raw[k - 1:k] != ["--config-env"]
            if not variable and re.search(r"['\"]", value) and not re.fullmatch(r"'[^'\"]+'|\"[^'\"]+\"", value):
                return True
        elif m := re.fullmatch(r"GIT_CONFIG_VALUE_(\d+)=(" + VARIABLE + ")", w):
            # its key named on this line must be one that may take a variable; with none named, git reads no pair
            # from this line (the residual of config set in another segment)
            variable = keys.get(m.group(1)) in VARIABLE_KEYS if m.group(1) in keys else not counted
        rest = re.sub(VARIABLE + "$", "", w) if variable else w
        if re.search(r"[<>$`*?\[{}#]", rest) or re.search(r"\\(?! )", rest):
            return True
    return False


# Round 22, the coordinator's call: the only keys git may be given inline, as HARN-001's, HARN-032's and LOG-4's tests
# set them. SAFE_KEYS take any plain value; RUN_KEYS run what they name, so only a value from their set; alias.* is
# judged by inline_alias_writes; every other key is refused, whatever its value.
SAFE_KEYS = {"user.name", "user.email", "color.ui"}
RUN_KEYS = {"core.editor": {"vi", "vim"}, "core.pager": {"cat"}}
GIT_GLOBAL_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path",
                       "--super-prefix", "--list-cmds", "--attr-source"}


def config_key(key: str) -> str | None:
    """A config key as git compares it (section and name lowercased; a subsection kept), or None when git's grammar
    refuses it."""
    parts = key.split(".")
    if len(parts) < 2 or not re.fullmatch(r"[A-Za-z0-9-]+", parts[0]) or \
            not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", parts[-1]):
        return None  # git's own grammar: it refuses such a key and runs nothing
    return ".".join([parts[0].lower(), *parts[1:-1], parts[-1].lower()])


def config_key_allowed(key: str, value: str | None, from_env: bool) -> bool:
    """Whether git may be given this key inline: a value None is a bare key (true), from_env a value git reads from
    the environment (--config-env, git's config environment), which is never judged."""
    name = config_key(key)
    if name is None:
        return True  # git dies on it (exit 128) before running anything; later rules still speak
    if name.startswith("alias.") and len(name.split(".")) == 2:
        return True  # inline_alias_writes judges it
    if name in SAFE_KEYS:
        return True
    if name in RUN_KEYS:
        return not from_env and value is not None and value.strip("'\"") in RUN_KEYS[name] and \
            value in (value.strip("'\""), f"'{value.strip(chr(39))}'", f'"{value.strip(chr(34))}"')
    return False


def sq_step(text: str, i: int) -> tuple[str, int] | None:
    """One single-quoted string of git's own quoting (`'\\''` and `'\\!'` for a quote and a bang) at i: its text and
    where it ends, or None when there is none."""
    if text[i:i + 1] != "'":
        return None
    out, i = "", i + 1
    while True:
        j = text.find("'", i)
        if j < 0:
            return None
        out, i = out + text[i:j], j + 1
        if text[i:i + 1] == "\\" and text[i + 1:i + 2] in ("'", "!") and text[i + 2:i + 3] == "'":
            out, i = out + text[i + 1], i + 3
            continue
        return out, i


def config_parameters(text: str) -> list[tuple[str, str | None]] | None:
    """GIT_CONFIG_PARAMETERS read as git reads it: `'key'='value'` or `'key=value'` entries apart by blanks; None when
    git couldn't parse it."""
    out, i = [], 0
    while True:
        while i < len(text) and text[i] in " \t\n\r":  # git's isspace
            i += 1
        if i >= len(text):
            return out
        step = sq_step(text, i)
        if step is None:
            return None
        key, i = step
        if text[i:i + 1] == "=":
            step = sq_step(text, i + 1)
            if step is None:
                return None
            value, i = step
            out.append((key, value))
        else:
            key, eq, value = key.partition("=")
            out.append((key.strip(" \t\n\r"), value if eq else None))  # git trims an old-style key (round 23)
        if i < len(text) and text[i] not in " \t\n\r":
            return None


CONFIG_TEXT = re.compile(r"(?i)(?:^|\s)-c|--config-env|GIT_CONFIG_")
GIT_NAMED = re.compile(r"(?:^|[\s;&|(){}!=`])(?:\S*/)?git(?=$|[\s;&|(){}`])")
# Programs after which the next command word is again a command (exec-style wrappers and shells), and programs known
# not to be git: a command word that is neither, or is built by an expansion, a glob or a brace, may be git.
EXEC_WRAPPERS = {"env", "sudo", "doas", "su", "runuser", "sg", "newgrp", "capsh", "flock", "watch", "xargs", "eval",
                 "nice", "ionice", "chrt", "taskset", "timeout", "command", "builtin", "exec", "nohup", "setsid",
                 "stdbuf", "unbuffer", "chronic", "chroot", "unshare", "nsenter", "script", "time", "busybox", "strace",
                 "pkexec", "setpriv", "firejail", "systemd-run", "parallel", "then", "do", "else", "if", "while",
                 "until", "coproc"} | SHELLS | {"ash", "mksh", "fish", "tcsh", "csh"}
NOT_GIT = {"python", "python3", "node", "deno", "perl", "ruby", "php", "lua", "awk", "gawk", "sed", "grep",
           "egrep", "rg", "jq", "yq", "echo", "printf", "cat", "head", "tail", "make", "npx",
           "uv", "uvx", "pip", "pip3", "pytest", "cargo", "go", "java", "gh", "curl", "wget",            "psql", "sqlite3", "mysql", "true", "false", "test", "[", "ls", "find", "cd", "mkdir", "touch", "cp", "mv",
           "rm", "chmod", "tar", "zip", "unzip", "diff", "sort", "uniq", "wc", "cut", "tr", "tee", "xxd", "base64",
           "openssl", "scp", "rsync", "code", "claude", "ruff", "mypy", "black", "eslint", "prettier",
           "tsc", "vitest", "jest", "playwright", "copier", "mutmut", "export", "declare", "local", "readonly", "set",
           "unset", "source", ".", "read", "exit", "return", "shift", "trap", "wait", "kill", "sleep", "date", "pwd"}


STRING_RUNNERS = SHELLS | {"ash", "mksh", "fish", "tcsh", "csh", "su", "runuser", "sg", "newgrp", "eval", "capsh",
                            "flock", "watch", "script", "tmux", "screen", "ssh", "env", "sudo", "doas", "pkexec",
                            "xargs", "parallel", "busybox", "nsenter", "unshare", "chroot", "systemd-run", "docker",
                            "kubectl", "machinectl", "setpriv", "firejail"}
SHELL_KEYWORDS = {"for", "select", "case", "in", "done", "fi", "esac", "{", "}", "function"}
STANDARD_BINS = {"/bin", "/usr/bin", "/usr/local/bin", "/sbin", "/usr/sbin"}


def git_could_run(cmd: str) -> bool:
    """The coordinator's trigger for config_text_refused: the text (quotes and escapes removed) names git or sets git's
    config environment, or a command word, read as bash splits the line, may be git: built by an expansion, a glob or
    a brace, a PATH set for it, or a program neither a wrapper nor known not to be git (a known name at a path off the
    standard ones counts as unknown). A string handed to a program that runs it is read the same way, to a bounded
    depth (round 27)."""
    text = re.sub(r"['\"\\]", "", cmd)
    return bool(re.search(r"(?i)GIT_CONFIG_", text) or GIT_NAMED.search(text) or
                re.search(r"(?i)(?:^|[^\w])PATH\+?=", text) or  # a search path set, exported or not (round 28)
                re.search(r"(?:^|\s)(?:-I\S*|-i|--replace\S*)(?=\s|$)", text) and re.search(r"\bxargs\b", text) or
                any(pattern_names_git(w) for w in re.split(r"[\s;&|()<>`,]+", text) if w)) or hidden_command(cmd, 0)


def pattern_names_git(word: str) -> bool:
    """Whether a word anywhere on the line is a pattern (a glob or a brace) whose last part can be git (round 28: a
    pattern given to another program, find's -exec, make's eval or an interpreter's system call, is expanded by a
    shell all the same)."""
    if not re.search(r"[*?\[{]", word):
        return False
    base = word.rstrip("/").rsplit("/", 1)[-1]
    for alt in brace_expanded(base) or [base]:
        try:
            if fnmatch.fnmatchcase("git", alt):
                return True
        except re.error:
            return True
    return False


def hidden_command(cmd: str, depth: int) -> bool:
    if depth > 3:
        return True
    for segment in segments(cmd):
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        if words and Path(words[0]).name in {"for", "select", "case"}:
            continue  # a loop or case header: its words aren't run
        command, wrapped = True, False
        for w in words:
            if not command:
                break
            if re.search(r"[$`*?\[{]", w) and w not in ("{", "[", "[["):
                return True
            if m := re.fullmatch(r"(\w+)=.*", w, re.S):
                if m.group(1).upper() == "PATH":
                    return True  # a search path set for the command: a known name may be git
                continue
            if wrapped and re.search(r"[ \t\n]", w):
                if hidden_command(w, depth + 1):
                    return True
                continue
            if re.fullmatch(r"-.*|\d[\w.]*", w, re.S) or w in SHELL_KEYWORDS or "=" in w:
                continue  # an option, a number, a keyword, or a word bash can't find as a program
            if w in {"then", "do", "else", "if", "while", "until", "time", "!", "coproc"}:
                continue  # a keyword before a command, not a wrapper with options
            name = Path(w).name
            if name in STRING_RUNNERS or name in EXEC_WRAPPERS:
                wrapped = True
                continue
            if "/" in w and str(Path(w).parent) not in STANDARD_BINS:
                return True  # a known name at another path may be a copy of git
            if name in NOT_GIT or re.fullmatch(r"python[\d.]*|pip[\d.]*|node\d*", name):
                command = wrapped  # after a wrapper, it may be an option's argument: keep reading
                continue
            return True
    return False


DOTTED_KEY = re.compile(r"(?<![\w.-])(?:-c|--config-env=?)?([A-Za-z0-9][A-Za-z0-9-]*(?:\.[^\s=.]+)*\.[A-Za-z][A-Za-z0-9-]*)"
                        r"=(\S*)")  # subsections never hold a dot here: no backtracking blowup (round 27)


def config_text_refused(cmd: str) -> bool:
    """Round 26: a line whose text, quotes and escapes removed, sets config (`-c`, `--config-env`, git's config
    environment) anywhere, a command string at any depth included, has every `section.key=value` in that text checked
    against the list, and a key built by an expansion, a glob or a brace refused, where git_could_run says git may
    read it. One pass over the text: git's name however spelled (or not named: a variable, a glob, xargs), a string
    however deep.
    Over-block by design: such text naming an unlisted key, in a message or another program's string, is refused."""
    cmd = re.sub(r"\\\r?\n", "", cmd)  # bash joins a continued line (round 27)
    kept = [i for i, c in enumerate(cmd) if c not in "'\"\\"]  # where each character of `text` sits in `cmd`
    open_at = quote_open(cmd)
    text = "".join(cmd[i] for i in kept)
    if not CONFIG_TEXT.search(text) or not git_could_run(cmd):
        return False
    for word in text.split():
        head = word.split("=", 1)[0]
        if "=" in word and "." in head and re.search(r"[$`*?\[{]", head):
            return True
    # (HARN-052 R8: the key ends where the shell ends the word, not at the next blank: `export GIT_CONFIG_KEY_0=
    # core.fsmonitor; git status` read `core.fsmonitor;`, which no key is, and let the program key through)
    for m in re.finditer(r"(?i)GIT_CONFIG_KEY_\d+=([^\s;&|()<>`]+)", text):
        name = config_key(m.group(1))
        if name is not None and name not in SAFE_KEYS:
            return True  # its value comes from the environment: only a key that takes any value
    for m in DOTTED_KEY.finditer(text):
        key, value = m.group(1), m.group(2)
        name = config_key(key)
        if name is None:
            continue  # git refuses it and runs nothing
        # Round 30: judged where it is written (a count per key let a plain one elsewhere vouch for this one).
        alone = written_alone(cmd, kept[m.start(1)], key, value, open_at)
        if name.startswith("alias.") and len(name.split(".")) == 2:
            if value not in ALIAS_SAFE or not alone:
                return True
        elif not config_key_allowed(key, value, False) or (name in RUN_KEYS and not alone):
            return True
    return False


def quote_open(cmd: str) -> list[str]:
    """For each position of the line, the quote the shell has open there ("" outside quotes). One pass."""
    state, out, i = "", [], 0
    while i < len(cmd):
        out.append(state)
        c = cmd[i]
        if c == "\\" and state != "'" and i + 1 < len(cmd):
            out.append(state)
            i += 2
            continue
        if state:
            state = "" if c == state else state
        elif c in "'\"":
            state = c
        i += 1
    return out


def written_alone(cmd: str, at: int, key: str, value: str, open_at: list[str]) -> bool:
    """Whether the setting whose key starts at `at` is written with this value alone: its blank-delimited stretch of
    the line, as written, is the key and the value, bare or quoted whole (the setting or the value, or git's own
    `'key'='value'`), behind an optional `-c`, `--config-env=` or `NAME=`, and every quote it opens it closes, so no
    quote carries a longer value past it, at whatever depth of command string it sits (round 30)."""
    start, end = at, at
    while start > 0 and cmd[start - 1] not in " \t\n":
        start -= 1
    while end < len(cmd) and cmd[end] not in " \t\n":
        end += 1  # the stretch's own length: a line of many settings stays linear
    word = cmd[start:end]
    k, v = re.escape(key), re.escape(value)
    m = re.fullmatch(rf"(?i)(?:[A-Za-z_]\w*=)?(['\"]*)(?:-c|--config-env=?)?(?:{k}=(?:{v}|'{v}'|\"{v}\")|'{k}'='{v}'|"
                     rf"\"{k}\"=\"{v}\")(['\"]*)[;&|)]*", word)
    if not value or m is None:
        return False
    lead, trail = m.group(1), m.group(2)
    # The quotes after it close, in order, those it opened and then at most the one open where it starts (round 31:
    # an extra quote opened there carried the rest of the line into the value).
    closes = trail[:len(lead)] == lead[::-1]
    extra = re.sub(r"''|\"\"", "", trail[len(lead):])  # an empty pair adds nothing
    return closes and extra in ("", open_at[start] if start < len(open_at) else "")


def inline_config_refused(segment: str, words: list[str], git_head: bool = False) -> bool:
    """A segment that runs git with inline config not plain or not of listed keys (rounds 20 to 25); the line's text
    at any depth is config_text_refused's (round 26)."""
    return (git_head or any(is_git_word(w) for w in raw_tokens(segment) or [])) and \
        (inline_config_unplain(segment, words) or inline_config_key_refused(segment))


def is_git_word(word: str) -> bool:
    """Whether a word as written runs git: its last piece after a glued opener or operator (a subshell's `(`, `!(`, a
    background `&`, which segments() doesn't split at), quotes removed, names git (rounds 23 and 24)."""
    return Path(re.split(r"[&|;(!{]", re.sub(r"['\"]", "", word))[-1]).name == "git"


def inline_config_key_refused(segment: str) -> bool:
    """Inline config of a key off the list (round 22): any key that isn't in SAFE_KEYS, RUN_KEYS (with a listed value)
    or alias.*, set by `-c` or `--config-env` among git's own options (a `-c` after the subcommand is the subcommand's,
    as LOG-4's `commit -cn`), or through git's config environment (GIT_CONFIG_PARAMETERS read as git reads it; the
    config files GIT_CONFIG_GLOBAL and GIT_CONFIG_SYSTEM name are HARN-032's, a residual here). Run on a segment
    inline_config_unplain passed."""
    raw = raw_tokens(segment) or []
    for w in raw:
        try:
            word = shlex.split(w, posix=True)[0] if w else ""
        except (ValueError, IndexError):
            return True
        m = re.search(r"(?i)(?:^|[&|;(!{])(GIT_CONFIG_\w*)=(.*)", word, re.S)  # behind a glued opener (rounds 23, 24)
        if not m:
            continue
        name, text = m.group(1), m.group(2)
        if re.fullmatch(r"GIT_CONFIG_KEY_\d+", name):
            if not config_key_allowed(text, None, True) or config_key(text) in RUN_KEYS or \
                    (config_key(text) or "").startswith("alias."):
                return True  # its value comes from the environment, so only a key that takes any value
        elif name.upper() == "GIT_CONFIG_PARAMETERS":
            pairs = config_parameters(text)
            if pairs is None or any(not config_key_allowed(key, value, False) or (
                    (config_key(key) or "").startswith("alias.") and value is not None and value not in ALIAS_SAFE)
                    for key, value in pairs):
                return True  # read as git reads it, by the same list (the coordinator's call)
    clean: set[int] = set()  # (HARN-049 round 3: where a scan that found nothing went: the rest from there is clean)
    for k, w in enumerate(raw):
        if not is_git_word(w):
            continue
        j, visited = k + 1, []
        while j < len(raw) and (raw[j].startswith("-") or past_redirect(raw, j)):
            if j in clean:  # a scan from j depends only on the words from j on: `git -C git -C …` stays linear
                break
            visited.append(j)
            if not raw[j].startswith("-"):
                j = past_redirect(raw, j)  # HARN-049
                continue
            opt = raw[j]
            if opt in ("-c", "--config-env"):
                setting = raw[j + 1] if j + 1 < len(raw) else ""
                j += 2
            elif opt.startswith("--config-env="):
                setting, j = opt[len("--config-env="):], j + 1
            elif opt.startswith("-c"):
                setting, j = opt[2:], j + 1
            else:
                j += 2 if opt in GIT_GLOBAL_WITH_ARG else 1
                continue
            env = opt.startswith("--config-env")
            key, eq, value = setting.partition("=")
            if not config_key_allowed(key, value if eq else None, env) or (env and not eq):
                return True
        clean.update(visited)
    return False


def inline_alias_writes(word: str, before: list[str]) -> bool:
    """An alias set for this command that isn't on the allowlist (round 6, narrowed after the merge with HARN-001 and
    round 17, the coordinator's call): through git's config environment or --config-env always (its value isn't on
    the line); with `-c`, unless the value, as the shell hands it to git, is one lowercase ASCII word in ALIAS_SAFE.
    `-c alias.x` with no value keeps HARN-001's contract."""
    if re.match(r"(?i)GIT_CONFIG_\w*=", word) or word.startswith("--config-env") or before == ["--config-env"]:
        return True
    if not (word.startswith("-c") or before == ["-c"]):
        return False
    setting = word[2:] if word.startswith("-c") else word
    if "=" not in setting:
        return False
    value = setting.split("=", 1)[1]
    return not (re.fullmatch(r"[a-z][a-z-]*", value, re.ASCII) and value in ALIAS_SAFE)


def guarded_git(args: list[str]) -> bool:
    """A git command whose subcommand writes the work tree (the ones git_restores_settings judges), or one whose
    subcommand a brace hides (round 11)."""
    i = 0  # an index, not a shrinking copy: a line of many options stays linear (ESC-279)
    while i < len(args) and (args[i].startswith("-") or past_redirect(args, i, pieces=True)):
        if not args[i].startswith("-"):
            i = past_redirect(args, i, pieces=True)  # HARN-049
            continue
        if "{" in args[i]:
            return True
        i += 2 if args[i] in GIT_OPTION_TAKES else 1
    return i < len(args) and ("{" in args[i] or args[i] in GIT_WRITES | {"checkout-index", "clean"})


GIO_VERBS = {"move": "mv", "copy": "cp", "rename": "mv", "trash": "rm", "remove": "rm"}
SETTINGS_HEADS = SETTINGS_WRITERS | SETTINGS_REMOVERS | {"git"}


def moves_shell(word: str) -> bool:
    """A word that is, or holds, cd, pushd or popd: as written, through its brace expansions (a cap passed counts),
    and in each piece between shell characters glued to it (round 14: `(cd`, `true&cd`)."""
    more = brace_expanded(word) if "{" in word else [word]
    if more is None:
        return True
    for x in [word, *more]:
        for piece in re.split(r"[()<>;&|`{}!]", x):
            if piece.lstrip("$\\") in ("cd", "pushd", "popd"):
                return True
    return False


def env_chdir(word: str) -> bool:
    """env's chdir option however GNU reads it: `-C`, a cluster holding C, `--chdir` abbreviated to `--c` (round 14)."""
    name = word.split("=", 1)[0]
    return (len(name) >= 3 and "--chdir".startswith(name)) or \
        (word.startswith("-") and not word.startswith("--") and "C" in word.split("=", 1)[0][1:])


def without_substitutions(cmd: str) -> str:
    """The command with every `$( … )` and backtick substitution removed, read as bash nests them (quotes inside
    count): a name built around one that holds a blank or a `;` (round 11) is read whole."""
    out, i, n = [], 0, len(cmd)
    while i < n:
        if cmd.startswith("$(", i):
            depth, j, quote = 1, i + 2, ""
            while j < n and depth:
                c = cmd[j]
                if c == "\\" and quote != "'":
                    j += 2
                    continue
                if quote:
                    quote = "" if c == quote else quote
                elif c in "'\"":
                    quote = c
                elif c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                j += 1
            i = j
            continue
        if cmd[i] == "`":
            j = cmd.find("`", i + 1)
            i = n if j < 0 else j + 1
            continue
        out.append(cmd[i])
        i += 1
    return "".join(out)


# HARN-051: programs whose `install` subcommand installs packages (settings_replaced_as_written): named right before
# the word, by their basename, it is theirs, not coreutils' install(1). (The JavaScript ones aren't named: this file
# names no package manager a block reason could send someone to, CPY-1; `cd x && … install .` stays refused there.)
PACKAGE_MANAGERS = {"pip", "pip3", "uv", "poetry", "pipx", "gem", "cargo", "go", "brew", "apt", "apt-get", "composer",
                    "conda", "mamba", "dnf", "yum", "apk", "bundle", "helm", "dotnet", "pdm", "hatch", "rustup"}


# HARN-051 R2 fix: an option that sends a package manager's files into a directory it names (`pip install --target .`
# after `cd .claude` replaced settings.json with a wheel's; `--upgrade --target .` in .keelokit replaced bin/): install
# read as before
# (R3 fix: and pip's abbreviations, `--targ .`, `--tar=.`, and a short option bundled after others, `-qUt .`)
PACKAGE_TARGET = re.compile(r"(?:^|\s)(?:-[a-zA-Z]*[tdp]\S*|--(?:ta(?:r(?:g(?:e(?:t)?)?)?)?|pref(?:i(?:x)?)?|roo?t?(?=[\s=]|$)|"
                            r"hom?e?(?=[\s=]|$)|src?(?=[\s=]|$)|install-dir|installroot|tool-path|bindir|working-dir|"
                            r"destdir|user-install)(?:\b|$))")


def settings_replaced(cmd: str) -> bool:
    """settings_replaced_as_written, and the same with substitutions removed (round 11)."""
    if settings_replaced_as_written(cmd):
        return True
    emptied = without_substitutions(cmd) if ("$(" in cmd or "`" in cmd) else cmd
    return emptied != cmd and settings_replaced_as_written(emptied)


def settings_replaced_as_written(cmd: str) -> bool:
    """HARN-034: a shell command that puts other settings in place or takes them away without naming a write the
    other checks read. Conservative token rules (rounds 5 and 6: every round found an option spelling that defeated a
    parser of cp's, git's or a wrapper's options): a writer, remover or git found at any word of a segment is judged
    from there, whatever runs it; a copy, move, link or install that mentions a `.claude`, a settings file or a
    settings directory in any word; a contents copy into the root or the home; a removal of a settings directory or
    file; the git routes of git_restores_settings and any alias set on the line; and, once the line moved the shell
    (cd, pushd, env -C), a settings file named on its own. Best effort like every shell rule (Residuals)."""
    bare = unquoted(cmd)
    parts = segments(cmd)
    moved = bool(CHDIR.search(bare)) or bool(re.search(r"(?:^|[;&|(){\n])[^\S\n]*pushd\b", bare)) or \
        any(moves_shell(w) for seg in dict.fromkeys(parts) for w in shell_words(seg))  # rounds 10, 13 and 14
    if config_text_refused(cmd):
        return True  # the whole line, so a pipe or an earlier segment feeding git is read with it (round 26)
    changed = False  # an earlier segment ran a writer or remover: a source may not be what it is now
    # A segment is judged from itself, the line, `moved` and `changed` alone: one already judged with the same
    # `changed` was allowed then and is now, and leaves `changed` as it did (a long line repeating a few segments
    # stays fast).
    judged_segments: dict[tuple[str, bool], bool] = {}
    for segment in parts:
        if (segment, changed) in judged_segments:
            changed = judged_segments[(segment, changed)]
            continue
        before = judged_segments[(segment, changed)] = changed  # what a segment that goes on to the next leaves
        try:
            words = shlex.split(segment, posix=True)
        except ValueError:
            words = segment.split()
        if not words:
            continue
        # Braces holding a quote or an escape (a quoted `}` and a blank) aren't expanded here either (round 10).
        braces, too_many = [], bool(re.search(r"\{[^}]*['\"\\]", segment))
        for w in words:
            more = brace_expanded(w) if "{" in w else [w]
            # Braces holding a comma or `..` that the guard can't expand (a brace nested inside, a quoted or escaped
            # one) count as past the cap (round 9).
            too_many = too_many or more is None or (more == [w] and re.search(r"\{[^ ]*(?:,|\.\.)[^ ]*\}", w))
            # The word as written and, after it, its non-empty expansions (round 11 dropped empty ones; round 12:
            # bash doesn't expand braces in quotes, so the word as written may be what runs). A brace left in git's
            # subcommand slot is refused there.
            braces += [w] + [x for x in (more or []) if x and x != w]
        words = with_pieces(braces)
        names = [w.split("=", 1)[1] if w.startswith("--coreutils-prog=") else Path(OPENERS.sub("", w)).name
                 for w in words]  # GNU's multi-call binary names its program in an option
        elsewhere = "env" in names and any(env_chdir(w) for w in words)
        away = moved or elsewhere
        # HARN-051: a reader's segment writes only what its redirections write (reader_targets: `cat
        # .claude/settings.json >/dev/null` wrote nothing there); any other, every word as before
        written = reader_targets(words, segment, cmd)
        written = words if written is None else written
        if WRITE_CMD.search(unquoted(segment)) and any(claude_settings(w) for w in written):
            return True  # a path holding a blank, which the other write checks skip (the managed file on macOS)
        if away and WRITE_CMD.search(unquoted(segment)) and \
                any(bare_settings_name(w) for w in (words[1:] if written is words else written)):
            return True
        positions = []
        for k, name in enumerate(names):
            # (R4 fix: the options read with their quotes and backslashes dropped, `'--target' .`, `-"t" .`)
            if name == "install" and k and names[k - 1] in PACKAGE_MANAGERS and \
                    not PACKAGE_TARGET.search(re.sub(r"['\"\\]", "", segment)) \
                    and not (names[k - 1] == "gem" and re.search(r"\s-i", re.sub(r"['\"\\]", "", segment))):
                continue  # HARN-051: `pip install`, `uv pip install`: the package manager's subcommand, no install(1)
            if name in SETTINGS_HEADS:
                positions.append((k, name))
            elif name == "gio" and k + 1 < len(words) and words[k + 1] in GIO_VERBS:
                positions.append((k + 1, GIO_VERBS[words[k + 1]]))
        if re.search(r"\$['\"]", segment) and ansi_c_command(segment):
            return True  # `$'…'` where a command is named: what runs can't be read (round 10)
        if inline_config_refused(segment, words, any(head == "git" for _, head in positions)):
            return True  # rounds 20 to 25, the coordinator's call: inline config on a plain line, of listed keys only
        if not positions:
            continue
        gits = [k for k, head in positions if head == "git"][:8]  # bounded: `git git git …` stays linear
        guarded = any(head != "git" for _, head in positions) or any(guarded_git(words[k + 1:]) for k in gits)
        if too_many and guarded:  # on git, only one that writes the work tree (round 10, the coordinator's call)
            return True  # braces past the cap, or that the guard can't expand, name paths it doesn't read
        if re.search(r"\$['\"]", segment) and guarded:
            return True  # `$'…'`/`$"…"` on a guarded command: bash's quoting, not decoded here (round 9)
        # Every word of the segment, as before round 18 (round 19: reading git's options only stopped at a redirection
        # or an empty expansion before `-c`); a subcommand's `-c` naming such config is an intended over-block.
        config = [(w, [w]) for w in words if re.match(r"(?i)GIT_CONFIG_\w*=", w)] + \
            [(w, words[k - 1:k]) for k, w in enumerate(words) if words[k - 1:k] in (["-c"], ["--config-env"]) or
             w.startswith(("-c", "--config-env"))]
        # Round 20: a redirection bash drops can sit between `-c` and its value, so once the segment holds such a word,
        # every word naming an alias or help.autocorrect is read as a value of it (`--config-env` the stricter).
        sets = ["--config-env"] if any(w.startswith("--config-env") for w in words) else \
            ["-c"] if any(w.startswith("-c") for w in words) else None
        if sets:
            config += [(w, sets) for w in words if "alias." in fold(w) or "help.autocorrect" in fold(w)]
        if any(("alias." in fold(w) and inline_alias_writes(w, before)) or
               ("help.autocorrect" in fold(w) and (before in (["-c"], ["--config-env"]) or before == [w] or
                                                   w.startswith(("-c", "--config-env"))))
               for w, before in config):  # help.autocorrect turns a misspelled subcommand into one (round 17)
            return True  # an alias set for the command that can write the work tree hides its subcommand (round 6)
        # Each word judged once; a position looks at the words after it (linear in the segment).
        n = len(words)
        after_bare, after_mention, after_removes = [False] * (n + 1), [False] * (n + 1), [False] * (n + 1)
        judged: dict[str, tuple[bool, bool, bool]] = {}  # a repeated word is judged once (each resolves paths)
        for k in range(n - 1, -1, -1):
            w = words[k]
            if w not in judged:
                judged[w] = (away and bare_settings_name(w), mentions_settings(w, moved),
                             not w.startswith("-") and (settings_dir(w, moved) or claude_settings(w)))
            bare_w, mention_w, removes_w = judged[w]
            after_bare[k] = after_bare[k + 1] or bare_w
            after_mention[k] = after_mention[k + 1] or mention_w
            after_removes[k] = after_removes[k + 1] or removes_w
        gits, copied = 0, False
        for k, head in positions:
            if head == "git":
                gits += 1
                if gits <= 8 and git_restores_settings(words[k + 1:], moved, elsewhere, quoted_ops(segment)):
                    return True
                continue
            if after_bare[k + 1]:
                return True
            if head in SETTINGS_REMOVERS and after_removes[k + 1]:
                return True
            if head in SETTINGS_WRITERS:
                if after_mention[k + 1]:
                    return True
                if not copied:  # the first writer's words hold every later one's
                    copied = True
                    if contents_into_home(head, words[k + 1:], away, changed):
                        return True
        changed = changed or any(head != "git" for _, head in positions)
        judged_segments[(segment, before)] = changed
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


GIT_INTERNALS_WHY = ("QA-2: .git/config and .git/hooks decide which git hooks run, and git's config files (the "
                     "repository's, ~/.gitconfig, the system's) name programs git runs; changing them is the person's "
                     "call")


def git_internal(target: str) -> bool:
    rel = harness_rel(target.lstrip(">"))
    # (HARN-052 R6: and its commondir, which points git at another config; and a git dir's config, commondir or hooks
    # wherever the path has one in the project, a link the line makes standing before it, `ln -s . x && echo … >>
    # x/.git/config`. The git dir itself is git_dir_destination's: only a copy, a move or a link into it writes there)
    return rel in (".git/config", ".git/config.worktree", ".git/commondir", ".git/hooks") or \
        rel.startswith(".git/hooks/") or \
        re.fullmatch(r"\.git/worktrees/[^/]+/config(?:\.worktree)?", rel) is not None or \
        re.fullmatch(r"(?:\.git/modules/.+|\.git/worktrees/[^/]+)/(?:config(?:\.worktree)?|commondir|hooks(?:/.*)?)",
                     rel) is not None or \
        (not posixpath.isabs(rel) and not rel.startswith("../") and
         re.search(r"(?:^|/)\.git/(?:config(?:\.worktree)?|commondir|hooks)(?:/|$)", rel) is not None) or \
        (posixpath.isabs(rel) and os.path.realpath(rel) in user_git_configs()) or \
        git_dir_internal(rel if posixpath.isabs(rel) else os.path.join(str(ROOT), rel))


def git_dir_internal(path: str) -> bool:
    """HARN-052 R5: an absolute path that is a config file or the hooks of the project's git dirs (git_dirs: a project
    that is a linked worktree keeps its config in the common dir, out of the project, `<main>/.git/config`), or of a
    submodule's or a worktree's git dir in them (`modules/<name>/config`), symlinks resolved."""
    real = os.path.realpath(path)
    for d in git_dirs():
        if inside(real, d):
            rel = os.path.relpath(real, d).replace(os.sep, "/")
            if re.fullmatch(r"(?:(?:modules/.+|worktrees/[^/]+)/)?(?:config(?:\.worktree)?|commondir|hooks(?:/.*)?)",
                            rel):
                return True
    return False



COPY_INTO = {"cp", "mv", "install", "ln", "gcp", "gmv", "ginstall", "gln"}


def git_dir_named(word: str) -> bool:
    """HARN-052 R6: the word names a git dir of the project as a whole (.git, a submodule's or a worktree's), symlinks
    resolved."""
    path = expand_word(word)
    real = os.path.realpath(path if posixpath.isabs(path) else os.path.join(str(ROOT), path))
    return any(inside(real, d) and re.fullmatch(r"\.|modules/.+|worktrees/[^/]+",
                                                 os.path.relpath(real, d).replace(os.sep, "/")) for d in git_dirs())


def cluster_t(word: str) -> str | None:
    """HARN-052 R7: in a short option cluster of cp, mv, install or ln, what -t takes (the rest of the cluster, "" for
    the next word), read left to right as coreutils does: an option that takes a value (-S, and install's -g, -m, -o)
    takes the rest of the cluster, so the `t` in `install -oroot` is the owner's, not -t. None when -t isn't there."""
    for i, c in enumerate(word[1:], 1):
        if c == "t":
            return word[i + 1:]
        if c in "Sgmo":
            return None
    return None


def git_dir_destination(segment: str) -> bool:
    """HARN-052 R6: a copy, a move or an install into a git dir (`cp evil/config .git`, `mv … .git/`, `cp -t .git …`)
    writes its config with no `.git/config` on the line, and a link to one or in one (`ln -s .git g && echo … >>
    g/config`) makes a name that reaches it; wherever the command stands on the segment (after env, sudo, xargs or
    find's -exec). A git dir as a copy's source (`cp -r .git /tmp/b`, `find .git … -exec cp {} ../packs/ \\;`)
    writes nothing in it."""
    try:
        words = shlex.split(segment, posix=True)
    except ValueError:
        words = segment.split()
    covered = 0
    for i, word in enumerate(words):
        # (HARN-052 R8: linear, each word read by one scan: a copy, move, install or link word inside an earlier one's
        # words, `mv a b & mv a b & …`, read with that one, whose named words cover its own)
        if posixpath.basename(word) not in COPY_INTO or i < covered:
            continue
        args, dest, dests, j = [], None, [], i + 1
        while j < len(words) and words[j] not in (";", "+", "\\", "\\;"):  # find's `\;`, the line cut at its `;`
            w = words[j]
            if m := REDIRECTION.match(w):  # (HARN-052 R8: bash takes a redirection out, `cp x .git 2>/dev/null`)
                j += 2 if m.end() == len(w) else 1
                continue
            name = w.partition("=")[0]
            # (HARN-052 R7: -t/--target-directory as coreutils reads it, not only the exact `-t`/`--target-directory`:
            # a long option abbreviated (`cp --target .git`, `--targ=.git`, the only `--t…` option these take), and -t
            # anywhere in a short cluster, glued to the rest (`cp -at.git`) or taking the next word (`cp -rt .git`,
            # `install -Dt .git`, `mv -ft .git`) — every one writes the config git reads next)
            if w.startswith("--") and len(name) >= 3 and "--target-directory".startswith(name):
                if "=" in w:
                    dest = w.split("=", 1)[1]
                elif j + 1 < len(words):
                    dest, j = words[j + 1], j + 1
                dests.append(dest)
            elif w.startswith("-") and w != "-" and not w.startswith("--") and cluster_t(w) is not None:
                rest = cluster_t(w)  # -t takes the rest of the cluster, else the next word
                if rest:
                    dest = rest
                elif j + 1 < len(words):
                    dest, j = words[j + 1], j + 1
                dests.append(dest)
            elif not w.startswith("-") or w == "-":
                args.append(w)
            j += 1
        inner = {posixpath.basename(w) for w in words[i + 1:j]} & COPY_INTO
        covered = j
        if inner:  # (each inner one names its last -t's directory or the last word, a link any of its words)
            named = [*dests, *args[-1:]] + (args if any(n.endswith("ln") for n in inner) else [])
            named += args if posixpath.basename(word).endswith("ln") else []
        else:
            named = [*args, dest] if posixpath.basename(word).endswith("ln") else [dest] if dest else \
                args[-1:] if len(args) > 1 else []
        named = list(dict.fromkeys(named))
        if any(w and git_dir_named(w) for w in named):
            return True
    return False

def user_git_configs() -> set[str]:
    """HARN-052 S1: the config files every git of the user reads (global and system), real paths: a shell write of one
    can set a key git runs as a program, as `git config --global` can."""
    home = os.path.expanduser("~")
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return {os.path.realpath(f) for f in (os.path.join(home, ".gitconfig"), os.path.join(xdg, "git", "config"),
                                          os.path.join(home, ".config", "git", "config"), "/etc/gitconfig")}


def seeds_env(segment: str) -> bool:
    """`cp <repo>/.env….example <dest>`: setting up a local .env from the repo's own example (ESC-288: only a
    repo-relative `.env*.example`, never an example from elsewhere)."""
    # (HARN-051: and a redirection of its messages to /dev/null or another descriptor after it, which writes no file)
    m = re.match(r"\s*cp\s+(?:-\w+\s+)*(\S+\.example)\s+(\S+)(?:\s+(?:[0-9]?>>?|&>>?)\s*/dev/null|\s+[0-9]?>&[0-9])*\s*$",
                 segment)
    # (R2 fix: and only onto a .env file: `cp .env.example .git/config 2>/dev/null` wrote git's config unread. R3 fix:
    # that check only once a redirection follows, as the form main read had none (`cp .env.example backend.env`), a
    # name ending in `.env` is one too, and none inside .keelokit, .githooks, .claude or .git)
    dest = m.group(2).rstrip("/") if m else ""
    if not m or m.end(2) < len(segment.rstrip()) and \
            (not re.match(r"\.env|.*\.env$", posixpath.basename(dest)) or
             harness_rel(dest).split("/")[0] in (".keelokit", ".githooks", ".claude", ".git")):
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


# HARN-040 round 3 (the coordinator's call, replacing a strict strip that trusted the lexer): where the strict reading
# may drop a message heredoc. Every line before the opener's holds none of PLAIN_BAN; the opener's line is a plain git
# command and its opener (`<<-` too), nothing else (a plain `cd` or `git add` joined by `&&` may come first), or the exact
# `-m "$(cat <<'EOF'` form, whose body is followed by a line starting with `)"`.
PLAIN_BAN = re.compile(r"['\"$`\\\[\]{}()#;&|<>\r]")
PLAIN_WORD = r"[^\s'\"$`\\\[\]{}()#;&|<>]+"
PLAIN_OPENER = re.compile(rf"[ \t]*(?:[A-Za-z_]\w*={PLAIN_WORD[:-1]}*[ \t]+)*(?:cd[ \t]+{PLAIN_WORD}[ \t]*&&[ \t]*)?"
                          rf"(?:git[ \t]+add(?:[ \t]+{PLAIN_WORD})+[ \t]*&&[ \t]*)?git(?P<args>(?:[ \t]+{PLAIN_WORD})+)"
                          rf"[ \t]*<<(?P<tabs>-?)[ \t]*(?:(?P<d1>\w+)|'(?P<d2>\w+)'|\"(?P<d3>\w+)\")[ \t]*")
CAT_OPENER = re.compile(rf"[ \t]*git[ \t]+commit(?:[ \t]+{PLAIN_WORD})*[ \t]+-m[ \t]+\"\$\(cat[ \t]+<<(?P<tabs>-?)[ \t]*'(?P<d1>\w+)'[ \t]*")


def plain_opener(line: str) -> tuple[str, bool, bool] | None:
    """The delimiter of a message heredoc opened on a plain line, whether its body must be followed by `)"`, and whether
    its lines lose their leading tabs (`<<-`)."""
    if (m := PLAIN_OPENER.fullmatch(line)) and re.search(r"(?:^|[ \t])(?:commit|tag)(?=[ \t]|$)", m.group("args")):
        return m.group("d1") or m.group("d2") or m.group("d3"), False, bool(m.group("tabs"))
    if m := CAT_OPENER.fullmatch(line):
        return m.group("d1"), True, bool(m.group("tabs"))
    return None


def strip_message_heredocs(cmd: str, eligible: dict[int, tuple[str, int]] | None = None,
                           bodies: list | None = None) -> str:
    """The body of a heredoc given to `git commit` or `git tag` is a message, not commands: dropped before the rules
    read the command (ESC-301), the line that starts it kept. A body whose delimiter line isn't there is kept: read as
    commands, it can't hide what follows (HARN-039 round 3: a reading that joined its last line onto the delimiter).
    HARN-040: with `eligible` (where the lexer reads a heredoc no shell or argument reader takes: its delimiter and
    where its body starts), a body is dropped only there, only when it starts on the line after the opener's (round 2),
    and only on a plain line after plain lines (plain_opener, round 3: the lexer is not trusted where a construct it
    misreads could sit), ending at a line that is exactly its delimiter; each body dropped is added to `bodies`, with
    whether its delimiter is quoted."""
    lines, out, i = cmd.split("\n"), [], 0
    at: dict[str, list[int]] = {}  # each line's text, tabs stripped -> where it is: one pass, then a search each
    starts, offset = [], 0
    for k, text in enumerate(lines):
        at.setdefault(text.strip("\t"), []).append(k)
        starts.append(offset)
        offset += len(text) + 1
    plain_before = True  # every line read so far holds none of PLAIN_BAN (round 3)
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = HEREDOC.search(line)
        before, plain_before = plain_before, plain_before and not PLAIN_BAN.search(line)
        if m and re.search(r"\bgit\b.*\b(?:commit|tag)\b", line[:m.start()]):
            end = m.group(2)
            places = at.get(end, [])
            k = bisect.bisect_left(places, i)
            if eligible is not None:
                opener = plain_opener(line) if before else None
                if opener is None or opener[0] != end or eligible.get(starts[i - 1] + m.start()) != \
                        (end, starts[i] if i < len(lines) else len(cmd)):
                    continue
                if k >= len(places) or (lines[places[k]].lstrip("\t") if opener[2] else lines[places[k]]) != end or \
                        opener[1] and not (places[k] + 1 < len(lines) and lines[places[k] + 1].startswith(')"')):
                    continue
                # Round 4: bash may end a body at a line that only starts with the delimiter (in `$(…)`, the delimiter
                # and the closing parenthesis): the first such line must be the one the body ends at.
                if any((lines[j].lstrip("\t") if opener[2] else lines[j]).startswith(end) for j in range(i, places[k])):
                    continue
                plain_before = False  # the body's lines come before any later opener: no second drop
            if k < len(places):
                if bodies is not None:
                    bodies.append((bool(m.group(1)), "\n".join(lines[i:places[k]])))
                i = places[k] + 1
                out.append(end)
    return "\n".join(out)


COMMENT_AFTER = " \t\n;&|()<>"
ARITHMETIC = ("A", "a", "B", "P", "K")  # K: a subscript `[…]`, where << is a shift too (round 4)
MAX_CONTINUATIONS = 500  # more, and the command is refused: each reading grows with them (round 2)
CONTINUATIONS_WHY = ("QA-2: this many line continuations (a backslash ending a line), or this many after comments, are more "
                     "than the guard reads: join the lines, or write the script to a file and run it")  # a `#` after one of these, or first, starts a comment
WORD_END = " \t\n;&|()<>"


def heredoc_word(cmd: str, i: int) -> tuple[int, str, bool, bool]:
    """The delimiter word of a heredoc starting at cmd[i]: (where it ends, the delimiter, whether it is quoted, whether
    the lexer reads it). A continuation inside it joins, as everywhere outside quotes, and quotes nothing (round 1); a
    backslash in double quotes escapes only what bash lets it (round 4). A word holding `$`, a backtick or a parenthesis,
    or an unclosed quote, is not read: no heredoc, and the lines after it are read as commands (round 4)."""
    word, quoted, n = [], False, len(cmd)
    while i < n and cmd[i] not in WORD_END:
        c = cmd[i]
        if c == "\\" and i + 1 < n:
            if cmd[i + 1] != "\n":
                quoted = True
                word.append(cmd[i + 1])
            i += 2
        elif c == "'" or (c == "$" and cmd.startswith("$'", i)):
            quoted, i = True, i + (2 if c == "$" else 1)  # bash's delimiter is the quoted text, no dollar (round 2)
            end = cmd.find("'", i)
            if end < 0:
                return n, "", False, False
            word.append(cmd[i:end])
            i = end + 1
        elif c == '"' or (c == "$" and cmd.startswith('$"', i)):
            quoted, i = True, i + (2 if c == "$" else 1)
            while i < n and cmd[i] != '"':
                if cmd[i] == "\\" and i + 1 < n and cmd[i + 1] in '"\\$`\n':
                    if cmd[i + 1] != "\n":
                        word.append(cmd[i + 1])
                    i += 2
                elif cmd[i] in "$`":
                    return n, "", False, False
                else:
                    word.append(cmd[i])
                    i += 1
            if i >= n:
                return n, "", False, False
            i += 1
        elif c in "$`":
            return i, "", False, False
        else:
            word.append(c)
            i += 1
    if i < n and cmd[i] in "()":
        return i, "", False, False
    return min(i, n), "".join(word), quoted, True


def heredoc_body(cmd: str, i: int, out: list[str], delimiter: str, quoted: bool, tabs: bool) -> int:
    """Copies the body of one heredoc from cmd[i] to its delimiter line, included, and returns where it ends. An
    unquoted body has its continuations removed, as bash does before it looks for the delimiter; a quoted one keeps
    its text, but a backslash ending a line is dropped so the newline stays a newline to the rules."""
    n = len(cmd)
    while i < n:
        end = cmd.find("\n", i)
        end = n if end < 0 else end
        line = cmd[i:end]
        if not quoted:
            while line.endswith("\\") and (len(line) - len(line.rstrip("\\"))) % 2 and end < n:
                nxt = cmd.find("\n", end + 1)
                nxt = n if nxt < 0 else nxt
                line, end = line[:-1] + cmd[end + 1:nxt], nxt
        done = (line.lstrip("\t") if tabs else line) == delimiter  # a quoted body's line as written (round 2)
        if quoted and line.endswith("\\") and end < n:
            line = line[:-1]
        out.append(line)
        i = end
        if i < n:
            out.append("\n")
            i += 1
        if done:
            break
    return i


@functools.lru_cache(maxsize=64)  # (HARN-047 R4 speed: as harness_removal)
def join_continuations(cmd: str) -> str:
    """HARN-039: the command with its line continuations read as bash reads them. A backslash-newline is removed
    outside quotes, in double quotes and in backticks, joining what it splits into one word (`gi\\<newline>t` is git);
    it is kept in single quotes and `$'…'`, and a comment or a quoted heredoc's line ends at the newline (the backslash
    is dropped there, so the next line stays a line of its own). A backslash ending the command is dropped. One pass.
    Where unsure, it joins: a continuation kept where bash removes it would split a word for both of bash_problem's
    readings, while one joined where bash keeps it only changes text main's reading still sees apart (round 1)."""
    out: list[str] = []
    # What is open: ' $' " ` ( a subshell, S a substitution ($( <( >( ), { a ${…} outside double quotes, and arithmetic,
    # where << is a shift: A $((…)), a ((…)), B $[…], P a group inside arithmetic, K a `[…]` (a subscript or a glob:
    # read as arithmetic, no heredoc and no comment inside, round 4).
    stack: list[str] = []
    heredocs: list[tuple[str, bool, bool]] = []  # read once the line ends: (delimiter, quoted, tabs stripped)
    prev, i, n = "\n", 0, len(cmd)  # prev: the last character read, "a" after one that can't end a word
    while i < n:
        top, c = stack[-1] if stack else "", cmd[i]
        if top in ("'", "$'"):
            if c == "\\" and top == "$'" and i + 1 < n:
                piece = cmd[i:i + 2]
            else:
                piece = c
                if c == "'":
                    stack.pop()
        elif c == "\\":
            if i + 1 == n:
                break  # nothing follows: dropped
            if cmd[i + 1] == "\n":
                i += 2
                continue
            out.append(cmd[i:i + 2])
            prev, i = "a", i + 2  # an escaped character is part of a word: no comment starts after it
            continue
        elif top == "`":
            piece = c
            if c == "`":
                stack.pop()
        elif c == "`":
            stack.append("`")
            piece = c
        elif cmd.startswith("$$", i):
            piece = "$$"  # the shell's pid: a quote after it is a plain one
        elif cmd.startswith("$((", i):
            stack.append("A")
            piece = "$(("
        elif cmd.startswith("$[", i):
            stack.append("B")
            piece = "$["
        elif cmd.startswith("$(", i):
            stack.append("S")
            piece = "$("
        elif top == '"':
            piece = c
            if c == '"':
                stack.pop()
        elif cmd.startswith("$'", i):
            stack.append("$'")
            piece = "$'"
        elif c in "'\"":
            stack.append(c)
            piece = c
        elif cmd.startswith("${", i):
            stack.append("{")
            piece = "${"
        elif top in ARITHMETIC:
            piece = c
            if c == "(":
                stack.append("P")
            elif c == "[":
                stack.append("K")
            elif top in "BK" and c == "]" or top == "P" and c == ")":
                stack.pop()
            elif top in "Aa" and cmd.startswith("))", i):
                stack.pop()
                piece = "))"
            elif top in "Aa" and c == ")":  # `$((cmd) )`: a substitution holding a subshell, not arithmetic (round 2)
                stack[-1] = "S" if top == "A" else "("
        elif top == "{":
            piece = c
            if c == "}":
                stack.pop()
        elif c == "[":
            stack.append("K")
            piece = c
        elif cmd.startswith(("<(", ">("), i):
            stack.append("S")
            piece = cmd[i:i + 2]
        elif c == "(":
            stack.append("a" if cmd.startswith("((", i) else "(")
            piece = "((" if stack[-1] == "a" else "("
        elif c == ")":
            piece = c
            if top in ("(", "S"):
                if stack.pop() == "S":
                    out.append(c)
                    prev, i = "a", i + 1  # a substitution is part of a word
                    continue
        elif c == "#" and prev in COMMENT_AFTER:
            end = cmd.find("\n", i)
            end = n if end < 0 else end
            piece = cmd[i:end]
            if piece.endswith("\\"):
                piece = piece[:-1]
            out.append(piece)
            prev, i = "#", end
            continue
        elif cmd.startswith("<<<", i):
            piece = "<<<"  # a here-string: no heredoc at its second `<` (round 4)
        elif cmd.startswith("<<", i):
            j = i + 2
            tabs = cmd.startswith("-", j)
            j += tabs
            while j < n and cmd[j] in " \t":
                j += 1
            end, delimiter, quoted, read = heredoc_word(cmd, j)
            if read and (delimiter or quoted):
                heredocs.append((delimiter, quoted, tabs))
            out.append(cmd[i:end])
            prev, i = "a", end
            continue
        elif c == "\n" and heredocs:
            out.append(c)
            i += 1
            for delimiter, quoted, tabs in heredocs:
                i = heredoc_body(cmd, i, out, delimiter, quoted, tabs)
            heredocs, prev = [], "\n"
            continue
        else:
            piece = c
        out.append(piece)
        prev = ")" if piece == "))" and top == "a" else "a" if piece in ("))", "]", ")") and top in ARITHMETIC else piece[-1]  # `((…))` is a command, $((…)) part of a word
        i += len(piece)
    return "".join(out)


def heredoc_span(cmd: str, i: int, delimiter: str, quoted: bool, tabs: bool, mode: int = 0) -> tuple[int, int] | None:
    """HARN-041 round 12: where a heredoc body starting at cmd[i] ends and where its delimiter line ends, found as
    heredoc_body finds the delimiter; None, so the lines stay commands (fail-closed), when no line is the delimiter
    or one before it begins with the delimiter and isn't it (`EOF)`, `EOF\\r`, ` EOF`: a shell may end there)."""
    n = len(cmd)
    while i < n:
        end = cmd.find("\n", i)
        end = n if end < 0 else end
        line, j = cmd[i:end], end
        if not quoted:
            while line.endswith("\\") and (len(line) - len(line.rstrip("\\"))) % 2 and j < n:
                nxt = cmd.find("\n", j + 1)
                nxt = n if nxt < 0 else nxt
                line, j = line[:-1] + cmd[j + 1:nxt], nxt
        candidate = line.lstrip("\t") if tabs else line
        if candidate == delimiter:
            return i, min(j + 1, n)
        if mode == 3:  # HARN-047 round 1: bash's own end: the delimiter line, or (in a substitution) `EOF)`
            if (delimiter or quoted) and candidate.startswith(delimiter + ")"):
                return i, i + len(line) - len(candidate) + len(delimiter)
        elif delimiter and candidate.strip().startswith(delimiter):
            if mode == 2:  # round 15: a shell that ends there (`EOF)` in a substitution); the rest of the line is text
                return i, i + len(line) - len(line.lstrip()) + len(delimiter)
            if mode == 0:
                return None
        i = j + 1
    return None


_PIECES: dict[tuple[str, bool, int], list[tuple[str, int]]] = {}


def heredoc_pieces(cmd: str, seal: bool = True, mode: int = 0) -> list[tuple[str, int]]:
    """HARN-041 round 12, the coordinator's rule: the command cut into its text and its heredoc bodies, each piece
    with the place of its `<<` (-1 for text). A heredoc starts where join_continuations's lexer reads one: `<<` or
    `<<-` outside quotes, comments, `$((…))`, `((…))`, `$[…]`, subscripts and `${…}`, not `<<<`, with a delimiter word
    the lexer reads (heredoc_word). Delimiter lines are no piece. A body heredoc_span finds no end for stays text, its
    lines read as commands, and so does every heredoc once the bodies read pass four times the command (fail-closed).
    The text and the bodies, in order, are the command without its delimiter lines."""
    if "<<" not in cmd:
        return [(cmd, -1)]
    if (hit := _PIECES.get((cmd, seal, mode))) is not None:
        return hit
    pieces: list[tuple[str, int]] = []
    stack: list[str] = []  # as join_continuations's
    heredocs: list[tuple[str, bool, bool, int]] = []  # read once the line ends: (delimiter, quoted, tabs, where)
    prev, i, n, cut = "\n", 0, len(cmd), 0
    work, limit, closed = 0, 4 * n + 4096, False
    while i < n:
        top, c, step = stack[-1] if stack else "", cmd[i], 1
        if top in ("'", "$'"):
            if c == "\\" and top == "$'" and i + 1 < n:
                step = 2
            elif c == "'":
                stack.pop()
        elif c == "\\":
            if i + 1 < n and cmd[i + 1] == "\n":
                i += 2
                continue
            prev, i = "a", i + 2
            continue
        elif top == "`":
            if c == "`":
                stack.pop()
        elif c == "`":
            stack.append("`")
        elif cmd.startswith("$$", i):
            step = 2
        elif cmd.startswith("$((", i):
            stack.append("A")
            step = 3
        elif cmd.startswith("$[", i):
            stack.append("B")
            step = 2
        elif cmd.startswith("$(", i):
            stack.append("S")
            step = 2
        elif top == '"':
            if c == '"':
                stack.pop()
        elif cmd.startswith("$'", i):
            stack.append("$'")
            step = 2
        elif c in "'\"":
            stack.append(c)
        elif cmd.startswith("${", i):
            stack.append("{")
            step = 2
        elif top in ARITHMETIC:
            if c == "(":
                stack.append("P")
            elif c == "[":
                stack.append("K")
            elif top in "BK" and c == "]" or top == "P" and c == ")":
                stack.pop()
            elif top in "Aa" and cmd.startswith("))", i):
                stack.pop()
                step = 2
            elif top in "Aa" and c == ")":
                stack[-1] = "S" if top == "A" else "("
        elif top == "{":
            if c == "}":
                stack.pop()
        elif c == "[":
            stack.append("K")
        elif cmd.startswith(("<(", ">("), i):
            stack.append("S")
            step = 2
        elif c == "(":
            stack.append("a" if cmd.startswith("((", i) else "(")
            step = 2 if stack[-1] == "a" else 1
        elif c == ")":
            if top in ("(", "S") and stack.pop() == "S":
                prev, i = "a", i + 1
                continue
        elif c == "#" and prev in COMMENT_AFTER:
            end = cmd.find("\n", i)
            prev, i = "#", n if end < 0 else end
            continue
        elif cmd.startswith("<<<", i):
            step = 3
        elif cmd.startswith("<<", i):
            j = i + 2
            tabs = cmd.startswith("-", j)
            j += tabs
            while j < n and cmd[j] in " \t":
                j += 1
            end, delimiter, quoted, read = heredoc_word(cmd, j)
            if read and (delimiter or quoted) and work <= limit and not closed:
                heredocs.append((delimiter, quoted, tabs, i))
            elif not read:
                closed = seal  # round 13: the lines after are commands, so no later `<<` starts a body
            prev, i = "a", end
            continue
        elif c == "\n" and heredocs:
            i += 1
            for delimiter, quoted, tabs, where in heredocs:
                span = heredoc_span(cmd, i, delimiter, quoted, tabs, mode if mode != 3 or "S" in stack else 1)  # (HARN-047 round 2)
                work += (span[1] if span else n) - i
                if span is None:
                    closed = seal  # round 13: no later `<<` starts a body inside these command lines
                    break  # this body's lines, and any later body's, are read as commands
                pieces += [(cmd[cut:i], -1), (cmd[i:span[0]], where)]
                i = cut = span[1]
            heredocs, prev = [], "\n"
            continue
        piece = cmd[i:i + step]
        prev = ")" if piece == "))" and top == "a" else "a" if piece in ("))", "]", ")") and top in ARITHMETIC else piece[-1]
        i += step
    pieces.append((cmd[cut:], -1))
    if len(_PIECES) > 4096:
        _PIECES.clear()
    _PIECES[(cmd, seal, mode)] = pieces
    return pieces


_CUT: dict[tuple[str, int, bool | str, bool, bool, bool], str] = {}
EXTGLOB = re.compile(r"[?*+@!]\(")  # an extended glob pattern's opening
LIVE_COMMENT = re.compile(r"[\"'\\`$(){}\[\]<>;&|]")  # what may change how the rules read the text after a comment


def comments_cut(cmd: str, depth: int = 0, brackets: bool | str = True, extglob: bool = False, tight: bool = False,
                 inner: bool = True) -> str:
    """HARN-046: the command with every shell comment cut, as bash reads one: a `#` that starts a word outside quotes,
    `$(…)`'s and backquotes' inner words included, not inside `${…}`, `$#`, arithmetic, a subscript or a word (`a#b`),
    found by heredoc_pieces's lexer (the same states, the same heredoc starts and ends). The newline that ends a comment
    stays. A heredoc body a receiver may read as its script (body_reader, as the location and fed rules keep them) is
    cut the same way in place, as a script of its own; inside such a body (depth 1 or more), a heredoc body that nothing
    reads as a script is dropped, its delimiter line kept (a quote in that document, `it's`, hid the script's later lines
    once a reading joined it). Any other body stays as written. A quote that a comment held (`# it's`) then opens
    nothing, so no line after it is read as quoted text: the reading is judged beside the raw one, any refusal counts.
    Where no comment cut holds a quote, a backslash, a `$`, a bracket, a redirection or a separator (LIVE_COMMENT), and
    no body changed, the command is returned as it is: those comments can't change how the text after them is read.
    With `brackets` False a `[` opens nothing (bash reads a lone `[`, `echo [ # it's`, as a character of its word, while
    the lexer reads a subscript to its `]` and cut no comment before it); with `brackets` "smart" a `[` opens a
    subscript only after a name that starts a word (`a[ #]=x`) or at a word's start inside an assignment's `=(…)`
    (round 1: a text holding both kinds fooled each of the other two). With `extglob`, `?(`, `*(`, `+(`, `@(` and `!(`
    open a pattern to its `)`, where a `#` starts no comment (round 1: `@( #)'`). A `#` right after `<&-` or `>&-`
    starts one (round 1: bash reads those as one operator), unless its `<` or `>` is escaped (round 2). With `tight`,
    only a `#` after a blank or a newline is cut (round 2: wherever the lexer and bash part on what ends a word, `)#`
    after a `case` pattern in `$(…)`, a cut where bash keeps the `#` in its word lost the rest of the line, while the
    raw reading was still blind after the comment's quote). bash_problem judges each cut its text calls for."""
    if "#" not in cmd and "<<" not in cmd:
        return cmd
    # (R4: a backquoted command's own quotes are read too (`inner`): bash reads its text as a script once the closing
    # backquote is found, so a `#` inside its quotes, `printf ' #'`, starts no comment; a cut there to the backquote took
    # the closing quote with it, and the quote it left open hid the later lines a comment's quote also hid, or joined
    # them into one command the rules refused, `git push` and a later `rm -f`)
    if (hit := _CUT.get((cmd, depth, brackets, extglob, tight, inner))) is not None:
        return hit
    keep = "<<" in cmd and body_reader("".join(t for t, op in heredoc_pieces(cmd) if op < 0), True)
    out: list[str] = []
    stack: list[str] = []  # as heredoc_pieces's
    heredocs: list[tuple[str, bool, bool]] = []
    prev, i, n, cut = "\n", 0, len(cmd), 0
    work, limit, closed, live = 0, 4 * n + 4096, False, False
    bq = ""  # with `inner`: the quote open inside the backquoted command at the top of the stack
    while i < n:
        top, c, step = stack[-1] if stack else "", cmd[i], 1
        if top in ("'", "$'"):
            if c == "\\" and top == "$'" and i + 1 < n:
                step = 2
            elif c == "'":
                stack.pop()
        elif c == "\\" and not (bq == "'" and top == "`" and cmd[i + 1:i + 2] not in ("`", "$", "\\")):
            if i + 1 < n and cmd[i + 1] == "\n":
                i += 2
                continue
            prev, i = "a", i + 2
            continue
        elif top == "`":
            if c == "`":
                stack.pop()
                bq = ""
            elif bq:
                bq = "" if c == bq[-1] else bq
            elif inner and c in "'\"":
                bq = "$'" if c == "'" and i and cmd[i - 1] == "$" else c
            elif c == "#" and (prev in COMMENT_AFTER + "`" or closed_descriptor(cmd, i)):
                # a backquoted command is read once its closing backquote is found: a comment in it ends there
                end = re.compile(r"\n|`").search(cmd, i)
                end = n if end is None else end.start()
                live = live or bool(LIVE_COMMENT.search(cmd, i, end))
                out.append(cmd[cut:i])
                prev, i = "#", end
                cut = end
                continue
        elif c == "`":
            stack.append("`")
        elif cmd.startswith("$$", i):
            step = 2
        elif cmd.startswith("$((", i):
            stack.append("A")
            step = 3
        elif cmd.startswith("$[", i):
            stack.append("B")
            step = 2
        elif cmd.startswith("$(", i):
            stack.append("S")
            step = 2
        elif top == '"':
            if c == '"':
                stack.pop()
        elif cmd.startswith("$'", i):
            stack.append("$'")
            step = 2
        elif c in "'\"":
            stack.append(c)
        elif cmd.startswith("${", i) and not (brackets is False and top in ARITHMETIC):
            stack.append("{")
            step = 2
        elif top in ARITHMETIC:
            # (round 3: with `brackets` False, as bash ends them: `$((…))` and `((…))` by parentheses alone, `$[…]` by
            # brackets alone, so `$(( [ ))` or `$[ ( ]` leaves no state open over a later comment)
            if c == "(" and not (brackets is False and top in "BK"):
                stack.append("P")
            elif c == "[" and not (brackets is False and top in "AaP"):
                stack.append("K")
            elif top in "BK" and c == "]" or top == "P" and c == ")":
                stack.pop()
            elif top in "Aa" and cmd.startswith("))", i):
                stack.pop()
                step = 2
            elif top in "Aa" and c == ")":
                stack[-1] = "S" if top == "A" else "("
        elif top == "{":
            if c == "}":
                stack.pop()
        elif c == "[" and (brackets is True or brackets == "smart" and subscript_starts(cmd, i, prev, top)):
            stack.append("K")
        elif cmd.startswith(("<(", ">("), i):
            stack.append("S")
            step = 2
        elif extglob and c in "?*+@!" and cmd.startswith("(", i + 1):
            stack.append("E")
            step = 2
        elif c == "(":
            # (round 2: a `(` glued to its word, `a=(`, `@(` with extglob off, is "C": its `)` ends no word)
            stack.append("a" if cmd.startswith("((", i) else "C" if i and cmd[i - 1] not in COMMENT_AFTER else "(")
            step = 2 if stack[-1] == "a" else 1
        elif c == ")":
            if top in ("(", "S", "C", "E"):
                if stack.pop() in ("S", "C", "E"):  # round 2: `a=(b)#`, `@(a)#`: the `#` is still the word's
                    prev, i = "a", i + 1
                    continue
        elif c == "#" and (prev in COMMENT_AFTER and (tight is False or prev in " \t\n") or
                           closed_descriptor(cmd, i)) and "E" not in stack:
            end = cmd.find("\n", i)
            end = n if end < 0 else end
            live = live or bool(LIVE_COMMENT.search(cmd, i, end))
            out.append(cmd[cut:i])
            prev, i = "#", end
            cut = end
            continue
        elif cmd.startswith("<<<", i):
            step = 3
        elif cmd.startswith("<<", i):
            j = i + 2
            tabs = cmd.startswith("-", j)
            j += tabs
            while j < n and cmd[j] in " \t":
                j += 1
            end, delimiter, quoted, read = heredoc_word(cmd, j)
            if read and (delimiter or quoted) and work <= limit and not closed:
                heredocs.append((delimiter, quoted, tabs))
            elif not read:
                closed = True
            prev, i = "a", end
            continue
        elif c == "\n" and heredocs:
            i += 1
            for delimiter, quoted, tabs in heredocs:
                span = heredoc_span(cmd, i, delimiter, quoted, tabs)
                work += (span[1] if span else n) - i
                if span is None:
                    closed = True
                    break  # this body's lines, and any later body's, are read as commands, as heredoc_pieces reads them
                body = cmd[i:span[0]]
                out.append(cmd[cut:i])
                out.append(comments_cut(body, depth + 1, brackets, extglob, tight, inner) if keep and depth < 3 else
                           "" if depth else body)
                live = live or out[-1] != body
                out.append(cmd[span[0]:span[1]])
                i = cut = span[1]
            heredocs, prev = [], "\n"
            continue
        piece = cmd[i:i + step]
        prev = ")" if piece == "))" and top == "a" else "a" if piece in ("))", "]", ")") and top in ARITHMETIC else piece[-1]
        i += step
    out.append(cmd[cut:])
    if len(_CUT) > 4096:
        _CUT.clear()
    _CUT[(cmd, depth, brackets, extglob, tight, inner)] = text = "".join(out) if live else cmd
    return text


def closed_descriptor(cmd: str, i: int) -> bool:
    """HARN-046 rounds 1 and 2: the `#` at cmd[i] follows a `<&-` or `>&-` operator, its `<` or `>` not escaped (an
    even run of backslashes before it): bash reads the operator as one token, so the `#` starts a comment."""
    if cmd[i - 3:i] not in ("<&-", ">&-"):
        return False
    j = i - 3
    while j and cmd[j - 1] == "\\":
        j -= 1
    return (i - 3 - j) % 2 == 0


ARRAY_NAME = re.compile(r"[A-Za-z_]\w*")
ARRAY_OPEN = re.compile(r"\+?=\(")
ARRAY_ERRORS = ";&|<>("  # what bash rejects unquoted inside an array literal (`<(` and `>(` are words)
ARRAY_WORD_START = " \t\n;&|()"


def array_word_end(cmd: str, i: int) -> int | None:
    """HARN-047: where the `(` of a compound array assignment word starting at cmd[i] stands (`a=(`, `a+=(`, `a[k]=(`,
    its subscript read with quotes and substitutions, round 1: `a["]"]=(`), or None."""
    if not (m := ARRAY_NAME.match(cmd, i)):
        return None
    j = m.end()
    if cmd.startswith("[", j):
        j = brace_end(cmd, j)
    return (m2.end() - 1) if (m2 := ARRAY_OPEN.match(cmd, j)) else None


def nested_array_error(cmd: str, start: int, depth: int) -> int | None:
    """HARN-047 round 2: where an array literal bash rejects stands in the unclosed substitution whose text starts at
    cmd[start] (`a=(x $(b=(y ( 'z`): bash parses that literal first, rejects it and drops the line. At most 4 words,
    one level deep."""
    tries = 0
    for j in range(start, min(len(cmd), start + 4096)):
        if (j == start or cmd[j - 1] in ARRAY_WORD_START) and (paren := array_word_end(cmd, j)) is not None:
            how, end = array_end(cmd, paren, 4)  # one level: each try may read to the end (linear, not 8 ** depth)
            if how == "error":
                return end
            tries += 1
            if tries >= 4:
                break
    return None


def array_end(cmd: str, i: int, depth: int = 0, escaped: bool = False) -> tuple[str, int]:
    """HARN-047: how the array literal whose `(` is at cmd[i] ends, as bash's compound-assignment parser reads it:
    ("close", after its `)`), ("error", where an unquoted `(`, `;`, `&`, `|`, `<` or `>` stands) or ("eof", len): a
    quote, a substitution or `${…}` that never ends. Newlines and comments are part of the literal."""
    n, prev = len(cmd), "("
    i += 1
    while i < n:
        c = cmd[i]
        if c == "\\":
            # (round 3: inside a substitution bash rejects an escaped operator in the literal too, `$(a=(x\; …`)
            if escaped and cmd[i + 1:i + 2] in tuple(ARRAY_ERRORS):
                return "error", i
            i, prev = i + 2, "a"
            continue
        if cmd.startswith("$$", i):  # (round 3: the shell's pid, `$$(` is `$$` and a rejected `(`)
            i, prev = i + 2, "a"
            continue
        if c == "'":
            i = cmd.find("'", i + 1)
            if i < 0:
                return "eof", n
            i, prev = i + 1, "a"
            continue
        if c == '"':
            i = double_quote_end(cmd, i)
            if i > n:
                return "eof", n
            prev = "a"
            continue
        if c == "`" or cmd.startswith(("$(", "$'", "<(", ">("), i):
            end = substitution_end(cmd, i if c == "`" else i + 1)
            if end > n or cmd[end - 1] not in (")" if cmd[i + 1:i + 2] == "(" else "`'"):
                if c in "$<>" and cmd[i + 1] == "(" and depth < 1 and (e := nested_array_error(cmd, i + 2, depth)) is not None:
                    return "error", e
                return "eof", n
            i, prev = end, "a"
            continue
        if cmd.startswith(("${", "$["), i) or c == "[" and prev in " \t\n(":  # (round 1: `[)]=x`, a subscript)
            end = brace_end(cmd, i + (c != "["))
            if end > n:
                return "eof", n
            i, prev = end, "a"
            continue
        if c == "#" and prev in " \t\n(":
            end = cmd.find("\n", i)
            if end < 0:
                return "eof", n
            i, prev = end, "#"
            continue
        if c == ")":
            return "close", i + 1
        if c in ARRAY_ERRORS:
            return "error", i
        prev, i = c, i + 1
    return "eof", n


def double_quote_end(cmd: str, i: int) -> int:
    """HARN-047: the index after the `"` that closes the double quote opened at cmd[i] (len + 1 if none)."""
    n = len(cmd)
    i += 1
    while i < n:
        c = cmd[i]
        if c == "\\" or cmd.startswith("$$", i):
            i += 2
        elif c == '"':
            return i + 1
        elif c == "`" or cmd.startswith("$(", i):
            end = substitution_end(cmd, i if c == "`" else i + 1)
            if end > n or cmd[end - 1] not in ")`":
                return n + 1
            i = end
        elif cmd.startswith("${", i):
            i = brace_end(cmd, i + 1)
        else:
            i += 1
    return n + 1


def brace_end(cmd: str, i: int) -> int:
    """HARN-047: the index after the `}` or `]` that closes the `{` or `[` at cmd[i] (len + 1 if none), quotes and
    nested openers of its own kind read."""
    n, opener = len(cmd), cmd[i]
    closer, depth = "}" if opener == "{" else "]", 0
    while i < n:
        c = cmd[i]
        if c == "\\" or cmd.startswith("$$", i):
            i += 2
            continue
        if c == "'":
            i = cmd.find("'", i + 1)
            if i < 0:
                return n + 1
        elif c == "`" or cmd.startswith("$(", i):  # (round 1: `a[$(echo ])]=(`)
            end = substitution_end(cmd, i if c == "`" else i + 1)
            if end > n or cmd[end - 1] not in ")`":
                return n + 1
            i = end - 1
        elif c == '"':
            i = double_quote_end(cmd, i) - 1
        elif c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    return n + 1


_ARRAYS: dict[str, tuple[str, ...]] = {}


def array_error_readings(cmd: str) -> tuple[str, ...]:
    """HARN-047: bash rejects an array literal that holds an unquoted `(`, `;`, `&`, `|`, `<` or `>` (`a=(x ( 'y`),
    reports a syntax error, drops the rest of the line it was reading, a quote that opens there included, and goes on
    with the next line; the lexer still read the dropped quote as open, so every later line was quoted text to the rules.
    The readings: the command with each such line dropped from the assignment (or the outermost `$(…)`, `<(…)` or
    double quote holding it) to its end, and the same with the whole line dropped (a `<<` earlier on it starts no
    heredoc, since bash ran nothing of that line). The newline stays. Heredoc bodies and backquoted commands are not
    scanned here (a backquoted command is read as a script of its own, by substitution_commands). Empty where no array
    literal is rejected."""
    if "=(" not in cmd:
        return ()
    if (hit := _ARRAYS.get(cmd)) is not None:
        return hit
    out_word: list[str] = []
    out_line: list[str] = []
    stack: list[tuple[str, int]] = []  # `"` and `$(`/`<(`/`>(`/`(` openers, with where each starts
    heredocs: list[tuple[str, bool, bool]] = []
    prev, i, n, cut, found = "\n", 0, len(cmd), 0, False
    while i < n:
        c = cmd[i]
        top = stack[-1][0] if stack else ""
        if c == "\\" or cmd.startswith("$$", i):  # (round 3: `$$` is one token)
            prev, i = "a", i + 2
            continue
        # (round 2: arithmetic and `${…}` are scanned inside, `$(( $(a=(…) ))`, `${x:-$(a=(…)}`, each a frame)
        if top == "A" and cmd.startswith("))", i) or top == "B" and c == "]" or top == "{" and c == "}":
            stack.pop()
            prev, i = "a", i + (2 if top == "A" else 1)
            continue
        if top == '"':
            if c == '"':
                stack.pop()
            elif cmd.startswith("$(", i) and not cmd.startswith("$((", i):
                stack.append(("S", i))
                prev, i = "(", i + 2  # (round 2: `"$(a=(…`, the word right after it)
                continue
            elif cmd.startswith(("${", "$((", "$["), i):
                stack.append(("A" if cmd.startswith("$((", i) else cmd[i + 1], i))
                prev, i = "a", i + (3 if cmd.startswith("$((", i) else 2)
                continue
            elif c == "`":
                i = substitution_end(cmd, i)
                continue
            i += 1
            continue
        if c == "'":
            end = cmd.find("'", i + 1)
            prev, i = "a", (n if end < 0 else end + 1)
            continue
        if c == '"':
            stack.append(('"', i))
            prev, i = "a", i + 1
            continue
        if c == "`" or cmd.startswith("$'", i):
            prev, i = "a", substitution_end(cmd, i if c == "`" else i + 1)
            continue
        if cmd.startswith(("${", "$((", "$["), i):
            stack.append(("A" if cmd.startswith("$((", i) else cmd[i + 1], i))
            prev, i = "a", i + (3 if cmd.startswith("$((", i) else 2)
            continue
        if cmd.startswith(("$(", "<(", ">("), i):
            stack.append(("S", i))
            prev, i = "(", i + 2
            continue
        if c == "(" and cmd.startswith("((", i) and prev in ARRAY_WORD_START:
            prev, i = "a", substitution_end(cmd, i)
            continue
        if c == "(":
            stack.append(("(", i))
        elif c == ")":
            if stack:
                stack.pop()
        elif c == "#" and prev in COMMENT_AFTER:
            end = cmd.find("\n", i)
            prev, i = "#", (n if end < 0 else end)
            continue
        elif cmd.startswith("<<<", i):
            prev, i = "<", i + 3
            continue
        elif cmd.startswith("<<", i):
            j = i + 2
            tabs = cmd.startswith("-", j)
            j += tabs
            while j < n and cmd[j] in " \t":
                j += 1
            end, delimiter, quoted, read = heredoc_word(cmd, j)
            if read and (delimiter or quoted):
                heredocs.append((delimiter, quoted, tabs))
            prev, i = "a", max(end, i + 2)
            continue
        elif c == "\n" and heredocs:
            i += 1
            for delimiter, quoted, tabs in heredocs:
                span = heredoc_span(cmd, i, delimiter, quoted, tabs, 3 if any(f == "S" for f, _ in stack) else 1)
                if span is None:
                    break  # the lines after are read as commands
                i = span[1]
            heredocs, prev = [], "\n"
            continue
        elif prev in ARRAY_WORD_START and (paren := array_word_end(cmd, i)) is not None:
            how, end = array_end(cmd, paren, 0, any(f == "S" for f, _ in stack))
            if how == "error":
                eol = cmd.find("\n", end)
                eol = n if eol < 0 else eol
                start = stack[0][1] if stack else i
                line = cmd.rfind("\n", 0, min(start, i)) + 1
                out_word.append(cmd[cut:start])
                out_line.append(cmd[cut:line])
                found, cut, stack, heredocs, prev, i = True, eol, [], [], "\n", eol
                continue
            prev, i = "a", end
            continue
        prev, i = c, i + 1
    readings: tuple[str, ...] = ()
    if found:
        readings = tuple(dict.fromkeys(("".join(out_word) + cmd[cut:], "".join(out_line) + cmd[cut:])))
    if len(_ARRAYS) > 4096:
        _ARRAYS.clear()
    _ARRAYS[cmd] = readings
    return readings


MAX_ARRAY_ERROR_LINE = 16_384  # longer, and a command holding an array literal bash rejects is refused unread
ARRAYS_WHY = ("QA-2: this long command holds an array assignment bash rejects (a syntax error that drops the rest "
              "of its line), which the guard can't read in its budget (HARN-047); fix the array or split the command")
MAX_SUBSTITUTIONS = 256  # inner commands read per text; more, and the rest are read as the text around them


def substitution_commands(cmd: str, depth: int = 0) -> list[str]:
    """HARN-047: the commands bash runs from the text's `$(…)`, backquotes, `<(…)` and `>(…)`, inside double quotes
    too, nested ones in turn (to a depth of MAX_SCRIPT_DEPTH + 1, at most MAX_SUBSTITUTIONS): each inner text, a
    backquoted one with bash's own escapes resolved. Single-quoted text, `$'…'`, arithmetic and comments are skipped;
    the caller drops the heredoc bodies first (a document runs nothing; a body a shell reads is judged as its script)."""
    out: list[str] = []
    i, n, dq, prev = 0, len(cmd), False, "\n"
    while i < n and len(out) < MAX_SUBSTITUTIONS:
        c = cmd[i]
        if c == "\\":
            i, prev = i + 2, "a"
            continue
        if c == '"':
            dq, prev, i = not dq, "a", i + 1
            continue
        if not dq and c == "'":
            end = cmd.find("'", i + 1)
            i, prev = (n if end < 0 else end + 1), "a"
            continue
        if not dq and c == "#" and prev in COMMENT_AFTER:
            end = cmd.find("\n", i)
            i, prev = (n if end < 0 else end), "#"
            continue
        if cmd.startswith("$'", i) and not dq:
            i, prev = substitution_end(cmd, i + 1), "a"
            continue
        if cmd.startswith(("$((", "$["), i):  # (round 1: a substitution inside arithmetic runs too, `$(( $(…) ))`)
            end = substitution_end(cmd, i + 1) if cmd.startswith("$((", i) else brace_end(cmd, i + 1)
            if cmd.startswith("$((", i) and cmd[end - 2:end] != "))":
                out.append(cmd[i + 2:end - 1])  # (round 2: `$((rm …) )` is a substitution holding a subshell)
            if depth < MAX_SCRIPT_DEPTH:
                out += substitution_commands(cmd[i + 2:min(end, n)], depth + 1)
            i, prev = end, "a"
            continue
        if c == "`" or cmd.startswith("$(", i) or (not dq and cmd.startswith(("<(", ">("), i)):
            start = i + (1 if c == "`" else 2)
            end = substitution_end(cmd, i if c == "`" else i + 1)
            inner = cmd[start:min(end - 1, n) if end <= n and cmd[end - 1] in ")`" else n]
            if c == "`":
                inner = re.sub(r"\\([\\`$])", r"\1", inner)
            out.append(inner)
            if depth < MAX_SCRIPT_DEPTH:
                out += substitution_commands(inner, depth + 1)
            i, prev = end, "a"
            continue
        prev, i = c, i + 1
    return out[:MAX_SUBSTITUTIONS]


def documents_dropped(cmd: str) -> str:
    """HARN-047: the command without its heredoc bodies and their delimiter lines, as heredoc_pieces reads them."""
    return "".join(t for t, op in heredoc_pieces(cmd) if op < 0) if "<<" in cmd else cmd


DOLLAR_DELIMITER = re.compile(r"<<(-?)[^\S\n]*([^\s;&|()<>`]*\$[^\s;&|()<>`]*)")


def literal_delimiters(cmd: str) -> str:
    """HARN-047 round 1: the command with each heredoc delimiter word holding `$` (`<<$x`, `<<"$x"`, `<<${x}`) read
    as bash reads it, literally (quotes removed, nothing expanded): the word and the first line after it that is that
    delimiter both become a plain word the lexer reads (heredoc_word reads no word holding `$`, and its body's lines
    stayed commands). At most 16."""
    if "<<" not in cmd or "$" not in cmd:
        return cmd
    for k in range(16):
        if not (m := DOLLAR_DELIMITER.search(cmd)):
            break
        word = m.group(2)
        literal = re.sub(r"[\"'\\]", "", word)
        token = f"KEELOKIT_DELIMITER_{k}"
        rest = cmd[m.end():]
        tabs = r"\t*" if m.group(1) else ""
        line = re.compile(r"(?m)^" + tabs + re.escape(literal) + r"(?=\)?$)")  # (round 2: `$x)` in a substitution)
        rest = line.sub(token, rest, count=1)
        cmd = cmd[:m.start(2)] + (f"'{token}'" if word != literal else token) + rest
    return cmd


_DOCS: dict[str, tuple[str, ...]] = {}
CLOSED_DELIMITER = re.compile(r"(<<-?[^\S\n]*(?:'[^'\n]*'|\"[^\"\n]*\"|[\w.-])+)\)")


def documents_texts(cmd: str) -> tuple[str, ...]:
    """HARN-047 round 1: the command without its heredoc documents as bash ends them: at the delimiter line alone
    (heredoc_pieces mode 1), or also at `EOF)` (mode 3, as in a substitution); a line that merely starts with the
    delimiter, `EOFs are fine`, is the body's. Both, and the same with `$` delimiters read literally
    (literal_delimiters)."""
    if "<<" not in cmd:
        return ()
    if (hit := _DOCS.get(cmd)) is not None:
        return hit
    literal = literal_delimiters(cmd)
    # (round 2: and a delimiter glued to a substitution's close, `$(cat <<EOF)`: bash reads the body from the next line)
    sources = [cmd, literal]
    if ")" in cmd:
        sources += [CLOSED_DELIMITER.sub(r"\1 )", c) for c in (cmd, literal)]
    texts = tuple(dict.fromkeys("".join(t for t, op in heredoc_pieces(c, mode=mode) if op < 0)
                                for c in dict.fromkeys(sources) for mode in (1, 3)))
    if len(_DOCS) > 4096:
        _DOCS.clear()
    _DOCS[cmd] = texts
    return texts


def hooks_bypassed(cmd: str) -> str | None:
    """GIT_NO_HOOKS on one text, as rules_problem reads it: its quotes emptied, and its words dequoted."""
    bare, words_read = unquoted(cmd), dequoted(cmd)
    for pattern, why in GIT_NO_HOOKS:
        if (need := GIT_NO_HOOKS_NEEDS.get(why)) and not (need.search(bare) or need.search(words_read)):
            continue
        if git_rule_search(pattern, bare) or git_rule_search(pattern, words_read):
            return why
    return None


_INNER: dict[str, str | None] = {}
SUBSTITUTIONS_WHY = ("QA-2: this command nests more command substitutions than the guard reads in its budget "
                     "(HARN-047); write the inner commands as commands of their own")


def joined_source(cmd: str, written: str) -> str:
    """HARN-047 round 3: the command as written when this reading joined its continuations (joined, blanked or bare,
    then perhaps with its message heredocs dropped) and it holds a heredoc, whose quoted bodies' backslashes join
    nothing; else the reading itself."""
    if written and written != cmd and "\\\n" in written and "<<" in written and "\\\n" not in cmd:
        return written
    return cmd


def substitution_problem(cmd: str, allow: list[dict] | None = None, depth: int = 0, written: str = "") -> str | None:
    """HARN-047: a harness deletion, a force push (or another hooks bypass) or a settings write inside a `$(…)`, a
    backquoted command or a process substitution, each inner text judged as a command of its own (`echo $(rm -rf
    .keelokit)`, `x="$(git push --force)"`): bash runs it, and the outer words hid it from those rules. The heredoc
    documents are dropped first as bash ends them (documents_texts; round 1: `EOF parsing …` in a commit message is
    the message's). A script a shell or eval inside runs (`$(bash -c '…')`) is judged as a command of its own (round 1).
    Each distinct inner text is judged once per process; inner texts longer in all than three times the command (deep
    nesting on a long line) are refused without reading (fail-closed)."""
    if not ("$(" in cmd or "`" in cmd or "<(" in cmd or ">(" in cmd):
        return None
    # (round 3: a reading that only joins continuations glued a quoted document's last line, `See docs\`, to its
    # delimiter, so the document never ended and its backquoted prose was read as commands: the documents are dropped
    # from the command as written, where a quoted body's backslash joins nothing, and each inner command is joined
    # after)
    source = joined_source(cmd, written)
    joined = source is not cmd
    inners = list(dict.fromkeys((re.sub(r"\\\r?\n", "", i) if joined else i)
                                for t in (documents_texts(source) or (source,)) for i in substitution_commands(t)))
    if sum(map(len, inners)) > 3 * len(cmd) + 8192:
        return SUBSTITUTIONS_WHY
    for inner in inners:
        if inner not in _INNER:
            if len(_INNER) > 4096:
                _INNER.clear()
            # (round 3: an inner command's own heredoc bodies are data, as bash reads them: its texts with the documents
            # dropped, a body a shell reads joined to its line; `$(cat <<EOF` … prose … `EOF)` is no command)
            texts = ((*documents_texts(inner), without_heredoc_bodies(inner, drop=True, mode=3)) if "<<" in inner
                     else (inner,))
            _INNER[inner] = next((why for t in dict.fromkeys(texts) if (why := (
                HARNESS_WHY if harness_removal(t) or interpreter_removal(t) else
                hooks_bypassed(t) or (SETTINGS_WHY if settings_replaced(t) else None)))), None)
        if why := _INNER[inner]:
            return why
        if depth < 3 and any(Path(w.lstrip("({!")).name in SCRIPT_SHELLS | COMMAND_C | {"eval", "env"}
                             for w in inner.split()):
            for segment in segments(inner):
                try:
                    split = shlex.split(segment, posix=True)
                    # (round 3: and behind a head, `( eval …`)
                    scripts = shell_scripts(split) + shell_scripts(harness_command_words(split, True))
                except ValueError:
                    scripts = []
                for script in scripts:
                    if why := bash_problem(script, allow, depth + 1):
                        return why
    return None


def subscript_starts(cmd: str, i: int, prev: str, top: str) -> bool:
    """HARN-046 round 1: the `[` at cmd[i] opens a subscript as bash reads one: after a name that starts its word
    (`a[ #]=x`, `declare a[1]`), or at a word's start inside an assignment's `=(…)` (`a=([ #]=x)`); a lone `[`, or one
    after anything else, is a character of its word (`echo [ # it's`)."""
    j = i
    while j and (cmd[j - 1].isalnum() or cmd[j - 1] == "_"):
        j -= 1
    if j < i:
        return not cmd[j].isdigit() and (not j or cmd[j - 1] in COMMENT_AFTER)
    return top == "C" and prev in COMMENT_AFTER


GROUP_HEREDOC = re.compile(r"[})][^\S\n]*(?:[0-9]*[<>][^\s<>]*[^\S\n]+)*[0-9]*<<")  # `} <<B`, `) 2>/dev/null <<B`
GROUP_READERS = SHELLS | {"eval", "source", "."}
GROUP_OUTPUT = re.compile(r"(?<![<>&\w])(?:[0-9]+|&)?>[>|&]?[^\S\n]*[^\s;&|()<>'\"\\`$]+(?=[\s;&|)]|$)")  # R4: `> out.yml`, `2>&1`


MAX_GROUP_HEREDOCS = 64
GROUPS_WHY = ("QA-2: this command feeds more heredocs to groups or subshells than the guard reads in its budget "
              "(HARN-046); write the script to a file and run it")


REDIRECT_WORD = re.compile(r"[0-9]*[<>][^\s<>]*")


def group_close(pre: str) -> tuple[int, int] | None:
    """HARN-046: the brace group or subshell that ends the text (a heredoc's start follows it, its redirections aside):
    where its `{` or `(` is and where its `}` or `)` is, read past quotes, escapes, `$(…)` and `${…}`; None when the
    text ends otherwise."""
    end = len(pre)
    while True:  # the redirections after it, read back from the end (round 3: a pattern searched from each place was
        while end and pre[end - 1] in " \t":  # quadratic on a long run of `<` or `>` before the start)
            end -= 1
        start = end
        while start and not pre[start - 1].isspace():
            start -= 1
        if start == end or not REDIRECT_WORD.fullmatch(pre, start, end):
            break
        end = start
    if not end or pre[end - 1] not in "})":
        return None
    stack: list[tuple[str, int]] = []
    quote, i, last = "", 0, None
    while i < end:
        c = pre[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            i += 1
        elif quote == '"':
            if c == '"':
                quote = ""
            elif pre.startswith("$(", i):
                stack.append(("S", i))
                i += 1
        elif c in "'\"":
            quote = c
        elif pre.startswith(("$(", "${", "<(", ">("), i):
            stack.append(("S" if pre[i + 1] == "(" else "$", i))
            i += 1
        elif c == "(":
            stack.append(("(", i))
        elif c == "{" and (i + 1 == end or pre[i + 1] in " \t\n") and (not i or pre[i - 1] in " \t\n;&|(){}"):
            stack.append(("{", i))
        elif c == "}" and stack and stack[-1][0] in "{$" and (stack[-1][0] == "$" or pre[i - 1] in " \t\n;&"):
            kind, at = stack.pop()
            last = (at, i) if kind == "{" else last
        elif c == ")" and stack and stack[-1][0] in "(S":
            kind, at = stack.pop()
            last = (at, i) if kind == "(" else last
        i += 1
    return last if last and last[1] == end - 1 and not quote else None


def group_reader(command: str) -> bool:
    """HARN-046 round 1: the command is a shell, source, eval or `.`: its first word as the shell joins it (`"."`,
    `\\source` too), after reserved words, a group's or subshell's opener, assignments and redirections, or any word
    behind a runner (`sudo bash`, `env X=1 sh`); a reader's name inside a quoted argument (`echo 'use sh'`) is none."""
    words = [w for w in line_words(command) if w not in ("{", "(", "!", "time")]
    k = 0
    while k < len(words):
        if re.fullmatch(r"[<>&]+", words[k]):  # a redirection and its target (line_words splits `2>f` in three)
            k += 2
        elif ASSIGNMENT.fullmatch(words[k]) or (words[k].isdigit() and k + 1 < len(words) and words[k + 1][:1] in ("<", ">")):
            k += 1
        else:
            break
    if k >= len(words):
        return False
    first = re.sub(r"[\\]", "", words[k])
    if first == "." or Path(first).name in GROUP_READERS:  # Path(".").name is ""
        return True
    return Path(first).name in COMMAND_RUNNERS and any(w == "." or Path(w).name in GROUP_READERS for w in words[k + 1:])


def group_heredoc_readings(cmd: str) -> list[str]:
    """HARN-046: a brace group or subshell whose heredoc is redirected after it (`{ … ; } <<B`, `( … ) <<B`) feeds the
    body to the commands inside; one of them that is a shell, source, eval or `.` reads it as its script. The readings
    here open every such group up to that command, the heredoc's start right after it and the group's later commands
    on a line after the body (`{ true; . /dev/stdin; git push; } <<B` read as `true; . /dev/stdin <<B`, the body, `B`,
    `git push`), so the rules read the body as that command's script: one reading with each group's first such command,
    one with its last, a group or subshell inside an opened one opened in turn (to a depth of three). Stricter, never
    looser: judged beside the raw reading, any refusal counts; a setting the body makes in a subshell counts after it."""
    out: list[str] = []
    for last in (False, True):
        text = cmd
        for _ in range(3):
            if not GROUP_HEREDOC.search(text):
                break
            pieces, at, cur = heredoc_pieces(text), [], 0
            for piece, op in pieces:  # where each piece is: the pieces are the text in order, less its delimiter lines
                k = text.find(piece, cur)
                if k < 0:
                    break
                at.append(k)
                cur = k + len(piece)
            edits: list[tuple[int, int, int, str]] = []  # (from, kind: 0 an insert, 1 a replacement, to, text)
            base = 0
            for p, (piece, op) in enumerate(pieces[:len(at)]):
                if op < 0:
                    base = at[p]
                    continue
                if (group := group_close(text[base:op])) is None:  # (a second start on a line has no text before it)
                    continue
                opened, closed = group
                inner = text[base + opened + 1:base + closed]
                readers = [m for m in re.finditer(r"[^;&|\n]+", inner) if group_reader(m.group())]
                if not readers:
                    continue
                m = readers[-1 if last else 0]
                # the group's commands after the reader run once the body is read: on a line after its delimiter
                after = next((at[q] for q in range(p + 1, len(at)) if pieces[q][1] < 0 and pieces[q][0]), len(text))
                edits.append((base + opened, 1, base + closed + 1, inner[:m.end()] + " "))
                # (R4: the group's output redirections stay on the group, read in the raw reading, not on the reader: on it,
                # `{ . ./.env; envsubst; } <<'EOF' > out.yml` read as `. ./.env <<'EOF' > out.yml`, and SEC-2 read a .env write)
                tail = base + closed + 1
                line_end = text.find("\n", tail) if "\n" in text[tail:] else len(text)
                seg = text[tail:line_end]
                if not re.search(r"[\"'\\`$(]", re.sub(r"<<-?[^\S\n]*'[^'\n]*'", "", seg)):  # a plain line: no quote it may cut
                    edits += [(r.start(), 1, r.end(), "") for r in GROUP_OUTPUT.finditer(text, tail, line_end)]
                if (rest := inner[m.end():].lstrip(" \t;&|")).strip():
                    edits.append((after, 0, after, "\n"[:not text[:after].endswith("\n")] + rest + "\n"))
            if not edits:
                break
            for start, _, end, new in sorted(edits, reverse=True):  # right to left; at one place, the insert first
                text = text[:start] + new + text[end:]
            if text not in out and text != cmd:
                out.append(text)
    return out


BARE_WORDISH = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-=+:,@%^~")
MAX_BARE_RESTARTS = 16  # lines that may end a comment or a CRLF line and continue: more, and the command is refused


def bare_reading(cmd: str) -> str | None:
    """HARN-039 round 4 (the coordinator's design): the command read with no quote, comment or heredoc detection at all,
    so that no state of the lexer can hide a word from it. A backslash-newline ends a line's continuation where the
    backslashes before the newline are odd in number (a local count, no quote state); continued lines are joined. A line
    holding `#`, or one ending in a backslash, a carriage return and a newline, may end where bash ends it (a comment, an
    escaped carriage return): its continuation is read both ways, joined and as a new line from the next line on. Then
    every escape is resolved (`\\x` is x for a word character, a placeholder letter for any other), and quotes, `#`,
    backticks and the openers bash's other parsers might drop text at (`<<`, `$(`, `${`) are taken out or spaced.
    None when more than MAX_BARE_RESTARTS lines would be read both ways, or the both-ways copies would outgrow twice
    the command: refused (CONTINUATIONS_WHY)."""
    lines = cmd.split("\n")
    out: list[str] = []  # the joined logical lines, then each restart's
    restarts: list[int] = []  # physical lines a restart begins at
    logical: list[str] = []
    for k, line in enumerate(lines):
        crlf = line.endswith("\r") and (len(line) - 1 - len(line[:-1].rstrip("\\"))) % 2 == 1
        go_on = k + 1 < len(lines) and ((len(line) - len(line.rstrip("\\"))) % 2 == 1 or crlf)
        if go_on and ("#" in line or crlf):
            restarts.append(k + 1)
        logical.append(line[:-2] if crlf and go_on else line[:-1] if go_on else line)
        if not go_on:
            out.append("".join(logical))
            logical = []
    if logical:
        out.append("".join(logical))
    if len(restarts) > MAX_BARE_RESTARTS:
        return None
    extra = 0
    for start in restarts:
        logical, k = [], start
        while k < len(lines):
            line = lines[k]
            crlf = line.endswith("\r") and (len(line) - 1 - len(line[:-1].rstrip("\\"))) % 2 == 1
            go_on = k + 1 < len(lines) and ((len(line) - len(line.rstrip("\\"))) % 2 == 1 or crlf)
            logical.append(line[:-2] if crlf and go_on else line[:-1] if go_on else line)
            k += 1
            if not go_on:
                break
        out.append("".join(logical))
        extra += len(out[-1])
        if extra > 2 * len(cmd):
            return None
    text = re.sub(r"\\(.)", lambda m: m.group(1) if m.group(1) in BARE_WORDISH else "_", "\n".join(out), flags=re.S)
    text = re.sub(r"\$(?=['\"])", "", text.rstrip("\\"))
    text = re.sub(r"['\"#`]", "", text)
    return text.replace("<<", "< <").replace("$(", "$ (").replace("${", "$ {")


ANSI_SIMPLE = {ord("a"): 7, ord("b"): 8, ord("e"): 27, ord("E"): 27, ord("f"): 12, ord("n"): 10, ord("r"): 13,
               ord("t"): 9, ord("v"): 11, ord("\\"): 92, ord("'"): 39, ord('"'): 34, ord("?"): 63}
HEX = b"0123456789abcdefABCDEF"


def utf8_any(code: int) -> bytes:
    """A code point in UTF-8 as bash writes it in a UTF-8 locale: surrogates and values past U+10FFFF included."""
    if code < 0x80:
        return bytes([code])
    for size, top in ((2, 0x7FF), (3, 0xFFFF), (4, 0x1FFFFF), (5, 0x3FFFFFF), (6, 0x7FFFFFFF)):
        if code <= top:
            tail = [0x80 | (code >> 6 * k) & 0x3F for k in range(size - 1)][::-1]
            return bytes([(0xFF << 8 - size) & 0xFF | code >> 6 * (size - 1), *tail])
    return b""


def ansi_c(body: str) -> str:
    """HARN-040: the text bash 5 builds from the inside of `$'…'`: \\a \\b \\e \\E \\f \\n \\r \\t \\v \\\\ \\' \\" \\?,
    \\NNN (octal, one to three digits), \\xHH and \\x{H…} (hex), \\uHHHH and \\UHHHHHHHH, \\cX (a control character); any
    other escape is kept as written. A byte of zero ends the string there, as in bash (checked against bash 5.2)."""
    data, out, i = body.encode("utf-8", "surrogateescape"), bytearray(), 0
    n = len(data)
    while i < n:
        c = data[i]
        if c != 92 or i + 1 >= n:
            out.append(c)
            i += 1
            continue
        e, i = data[i + 1], i + 2
        value: int | None = None
        if e in ANSI_SIMPLE:
            value = ANSI_SIMPLE[e]
        elif 48 <= e <= 55:  # octal: this digit and up to two more
            j = i
            while j < n and j < i + 2 and 48 <= data[j] <= 55:
                j += 1
            value, i = int(data[i - 1:j], 8) & 0xFF, j
        elif e == ord("x"):
            j = i + 1 if i < n and data[i] == ord("{") else i
            k = j
            while k < n and data[k] in HEX and (j > i or k < j + 2):
                k += 1
            if j > i:  # \x{…}: any number of digits, then the brace if it is there; none is a zero
                value = int(data[j:k] or b"0", 16) & 0xFF
                i = k + 1 if k < n and data[k] == ord("}") else k
            elif k > j:
                value, i = int(data[j:k], 16), k
            else:
                out += b"\\x"
                continue
        elif e in (ord("u"), ord("U")):
            k = i
            while k < n and data[k] in HEX and k < i + (4 if e == ord("u") else 8):
                k += 1
            if k == i:
                out += data[i - 2:i]
                continue
            code = int(data[i:k], 16)
            if code == 0:
                break
            out += utf8_any(code)
            i = k
            continue
        elif e == ord("c") and i < n:
            x = data[i]
            i += 2 if x == 92 and i + 1 < n and data[i + 1] == 92 else 1
            value = 127 if x == ord("?") else x & 0x1F
        else:
            out += data[i - 2:i]
            continue
        if value == 0:
            break
        out.append(value)
    return out.decode("utf-8", "surrogateescape")


def sq_quoted(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


PARAM_NAME = re.compile(r"!?(?:[A-Za-z_]\w*|\d+|[@*#?$!-])(?:\[[^\]]*\])?", re.S)


def default_word(inner: str) -> str | None:
    """The word a `${…}` (its inside given) can produce whatever the variable holds, or None: the word of
    `${name:-word}`, `-`, `:=`, `=`, `:+` and `+`, and the replacement of `${name/pattern/replacement}` (and `//`, `/#`,
    `/%`), which a pattern matching the whole value turns into the whole result."""
    m = PARAM_NAME.match(inner)
    if not m:
        return None
    rest = inner[m.end():]
    if op := re.match(r":?[-=+]", rest):
        return rest[op.end():]
    if rest.startswith("/"):
        i, rest = 0, rest[2:] if rest[1:2] in ("/", "#", "%") else rest[1:]
        while i < len(rest) and rest[i] != "/":
            i += 2 if rest[i] == "\\" else 1
        return rest[i + 1:]
    return None


MAX_NESTING = 64  # quotes, substitutions and `${…}` nested deeper than this: refused (EXPANSIONS_WHY)
EXPANSIONS_WHY = ("QA-2: this command nests quotes, substitutions or parameter expansions deeper than the guard reads: "
                  "write the script to a file and run it")
PLAIN = {"top": re.compile(r"[^\\'\"$`#<>;&|()\n\[]+"), "word": re.compile(r"[^\\'\"$` \t\n;&|()<>]+"),
         "dq": re.compile(r"[^\\\"$`]+"), "brace": re.compile(r"[^\\'\"$`}\[]+"), "dqbrace": re.compile(r"[^\\'\"$`}\[]+"),
         "arith": re.compile(r"[^\\'\"$`()\[\]]+"), "bracket": re.compile(r"[^\\'\"$`()\[\] \t\n;&|<>]+")}
COMMANDS = ("top", "sub", "bq")  # contexts where a command is read: comments, heredocs, separators
CLOSERS = {"dq": '"', "brace": "}", "dqbrace": "}", "bq": "`"}


class TooDeep(Exception):
    pass


class Expander:
    """HARN-040: one pass of a small bash lexer over a reading of the command, writing it back with the words bash
    builds by expansion spelled out: each `$'…'` decoded (single-quoted, or escaped for the double quotes it sits in),
    `$"…"` read as "…", and, with `defaults` set, each `${…}` that can produce a word of the command's own (default_word)
    replaced by that word ("word") or by nothing ("empty"), nested ones too. Quotes, substitutions, backticks, `${…}`
    (in double quotes too, where bash decodes `$'…'` as well), comments, arithmetic and heredoc bodies are followed as
    bash follows them; with nothing to spell out the text comes back as written. With `record`, each heredoc (where its
    opener is, its delimiter, quoting and body) and here-string (its word, spelled out) is listed, with where the
    simple command it belongs to starts."""

    def __init__(self, text: str, defaults: str | None = None, record: list | None = None, clean: bool = False):
        self.text, self.defaults, self.record, self.n, self.clean = text, defaults, record, len(text), clean
        self.pending: list[dict] = []  # heredocs whose bodies start after the next newline of their own level
        self.frames = 0  # how many contexts have been opened: each heredoc belongs to the one it was opened in
        self.bracket_in_brace = False  # a `[…]` read now ends at its `]` only (in `${…}`, `$[…]` or arithmetic)

    def run(self) -> str:
        return self.parse(0, "top", 0)[0]

    def bodies(self, i: int, frame: int) -> tuple[str, int]:
        """Reads the bodies of the heredocs pending in this context from i (just past one of its newlines): returns what
        is written back (them, or with `clean` their delimiter lines only) and where they end. A newline inside a
        substitution reads none of the outer command's heredocs, as in bash (round 2)."""
        text, out = self.text, []
        for doc in [d for d in self.pending if d["frame"] == frame]:
            start, doc["body"], doc["body_at"] = i, None, i
            while i < self.n:
                end = text.find("\n", i)
                end = self.n if end < 0 else end
                line, i = text[i:end], min(end + 1, self.n)
                if (line.lstrip("\t") if doc["tabs"] else line) == doc["delimiter"]:
                    doc["body"] = text[start:end - len(line)]
                    out.append(text[end - len(line):i] if self.clean else text[start:i])
                    break
            if doc["body"] is None:
                doc["body"] = text[start:]
                out.append("" if self.clean else doc["body"])
        self.pending = [d for d in self.pending if d["frame"] != frame]
        return "".join(out), i

    def nested(self, out: list[str], opener: str, at: int, ctx: str, depth: int) -> int:
        """Reads a context opened by `opener` at `at` and writes it back; returns where it ends."""
        inner, i, closed = self.parse(at + len(opener), ctx, depth + 1)
        out.append(opener + inner + (self.text[i - 1] if closed else ""))
        return i

    def arithmetic(self, out: list[str], opener: str, at: int, depth: int) -> int:
        """Reads `$((…))` or `((…))` (to its first `)` at depth zero, then the second if it is there)."""
        before = len(out)
        i = self.nested(out, opener, at, "arith", depth)
        if out[before].endswith(")") and self.text.startswith(")", i):
            out.append(")")
            i += 1
        return i

    def parse(self, i: int, ctx: str, depth: int) -> tuple[str, int, bool]:
        """Reads from i in a context: top; dq (to `"`); brace or dqbrace (to `}`, dqbrace inside double quotes); sub
        (to its `)`); arith (to its `)`); bracket (a `[…]`: to `]`, or before a blank or an operator outside `${…}`);
        bq (to the backtick); word (a here-string's word, to a blank or an operator). Returns what it wrote back,
        where it stopped, and whether the context's closing character was there."""
        if depth > MAX_NESTING:
            raise TooDeep
        text, n, out = self.text, self.n, []
        parens, seg, word_start = 0, i, True  # seg: where the current simple command starts
        self.frames += 1
        frame = self.frames
        plain = PLAIN.get(ctx, PLAIN["top"])
        in_brace = ctx in ("brace", "dqbrace")
        while i < n:
            m = plain.match(text, i)
            if m:
                out.append(m.group())
                i = m.end()
                word_start = text[i - 1] in " \t"
                continue
            c = text[i]
            if CLOSERS.get(ctx) == c or ctx in ("sub", "arith") and c == ")" and parens == 0 or \
                    ctx == "bracket" and c == "]" and parens == 0:
                return "".join(out), i + 1, True
            if ctx == "word" and c in " \t\n;&|()<>" or \
                    ctx == "bracket" and c in " \t\n;&|<>" and not self.bracket_in_brace:
                return "".join(out), i, False
            if c == "\\":
                out.append(text[i:i + 2])
                i, word_start = i + 2, False
                continue
            word_start, was_start = False, word_start
            if c == "$":
                if text.startswith("${", i):
                    inner, i, closed = self.parse(i + 2, "dqbrace" if ctx in ("dq", "dqbrace") else "brace", depth + 1)
                    word = default_word(inner) if closed and self.defaults else None
                    out.append("${" + inner + "}" * closed if word is None else word if self.defaults == "word" else "")
                elif text.startswith("$[", i):
                    saved, self.bracket_in_brace = self.bracket_in_brace, True
                    i = self.nested(out, "$[", i, "bracket", depth)
                    self.bracket_in_brace = saved
                elif text.startswith("$((", i):
                    i = self.arithmetic(out, "$((", i, depth)
                elif text.startswith("$(", i):
                    i = self.nested(out, "$(", i, "sub", depth)
                elif text.startswith("$'", i) and ctx != "dq":
                    end = i + 2
                    while end < n and text[end] != "'":
                        end += 2 if text[end] == "\\" else 1
                    decoded = ansi_c(text[i + 2:min(end, n)])
                    out.append(decoded if ctx == "dqbrace" else sq_quoted(decoded))  # bash expands it again there
                    i = end + 1
                elif text.startswith('$"', i) and ctx != "dq":
                    inner, i, closed = self.parse(i + 2, "dq", depth + 1)
                    out.append('"' + inner + '"' * closed)
                else:
                    out.append(c)
                    i += 1
                continue
            if c == "`":
                i = self.nested(out, "`", i, "bq", depth)
                continue
            if ctx == "dq":
                out.append(c)
                i += 1
                continue
            if c == '"':
                i = self.nested(out, '"', i, "dq", depth)
                continue
            if c == "'" and ctx != "dqbrace":
                end = text.find("'", i + 1)
                end = n - 1 if end < 0 else end
                out.append(text[i:end + 1])
                i = end + 1
                continue
            if c == "[" and ctx != "word":
                saved, self.bracket_in_brace = self.bracket_in_brace, in_brace or ctx == "arith" or \
                    ctx == "bracket" and self.bracket_in_brace
                i = self.nested(out, "[", i, "bracket", depth)
                self.bracket_in_brace = saved
                continue
            if ctx in ("arith", "bracket", "sub") and c in "()":
                parens += 1 if c == "(" else -1
            if ctx not in COMMANDS:
                out.append(c)
                i += 1
                continue
            if c == "#" and was_start:
                end = text.find("\n", i)
                end = n if end < 0 else end
                out.append("" if self.clean else text[i:end])
                i, word_start = end, True
                continue
            if text.startswith("((", i) and was_start:
                i = self.arithmetic(out, "((", i, depth)
                continue
            if text.startswith(("<(", ">("), i):
                i = self.nested(out, text[i:i + 2], i, "sub", depth)
                continue
            if text.startswith("<<<", i):
                j = i + 3
                while j < n and text[j] in " \t":
                    j += 1
                word, k, _ = self.parse(j, "word", depth + 1)
                if self.record is not None:
                    self.record.append({"kind": "string", "at": i, "seg": seg, "word": word})
                out.append(text[i:j] + word)
                i = k
                continue
            if text.startswith("<<", i):
                j = i + 2
                tabs = text.startswith("-", j)
                j += tabs
                while j < n and text[j] in " \t":
                    j += 1
                end, delimiter, quoted, read = heredoc_word(text, j)
                if read and (delimiter or quoted):
                    doc = {"kind": "doc", "at": i, "seg": seg, "delimiter": delimiter, "quoted": quoted, "tabs": tabs, "frame": frame,
                           "body": ""}
                    self.pending.append(doc)
                    if self.record is not None:
                        self.record.append(doc)
                out.append(text[i:end])
                i = end
                continue
            out.append(c)
            i += 1
            if c == "\n" and any(d["frame"] == frame for d in self.pending):
                body, i = self.bodies(i, frame)
                out.append(body)
            if c in ";&|\n()":
                seg = i
            word_start = c in " \t\n;&|()<>"
        return "".join(out), i, False


def expanded(text: str, defaults: str | None = None, record: list | None = None, clean: bool = False) -> str | None:
    """Expander's reading of the text; None when it nests deeper than MAX_NESTING (refused: EXPANSIONS_WHY)."""
    try:
        return Expander(text, defaults, record, clean).run()
    except (TooDeep, RecursionError):
        return None


STATELESS_ANSI = re.compile(r"\$'((?:[^'\\]|\\.)*)'|\$(?=\")", re.S)
STATELESS_DEFAULT = re.compile(r"\$\{!?(?:[A-Za-z_]\w*|\d+|[@*#?$!-])(?:\[[^\]{}]*\])?"
                               r"(?::?[-=+]([^{}]*)|/[/#%]?(?:\\.|[^/{}\\])*(?:/([^{}]*))?)\}", re.S)


def stateless(text: str, defaults: str | None = None) -> str:
    """HARN-040: the expansions read with no quote state at all, the backstop for a lexer that misreads one: every
    `$'…'` decoded in place, bare, `$"` read as `"`, and with `defaults`, each innermost `${…}` that can produce a word
    (default_word) replaced by that word or by nothing, again until none is left (at most MAX_NESTING times)."""
    text = STATELESS_ANSI.sub(lambda m: ansi_c(m.group(1)) if m.group(1) is not None else "", text)
    for _ in range(MAX_NESTING if defaults else 0):
        text, count = STATELESS_DEFAULT.subn(
            lambda m: (m.group(1) if m.group(1) is not None else m.group(2) or "") if defaults == "word" else "", text)
        if not count:
            break
    return text


# Programs that read their standard input as a script or as arguments: a heredoc or a here-string given to a line that
# holds one is judged as what it runs (HARN-040), and its body is never dropped as a message.
STDIN_RUNNERS = (STRING_RUNNERS | {"source", "."}) - {"env", "sudo", "doas", "pkexec", "flock", "watch", "nsenter",
                                                     "unshare", "chroot", "systemd-run", "setpriv", "firejail", "capsh"}


XARGS_TAKES = {"-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s", "--arg-file", "--delimiter", "--max-args",
               "--max-lines", "--max-procs", "--max-chars", "--replace", "--eof", "--process-slot-var"}


def command_names(text: str) -> set[str]:
    """The names a text's words could run as: each word between blanks and operators, quotes and openers dropped,
    its last path component."""
    return {Path(w.strip("'\"$`!")).name or w for w in re.split(r"[\s;&|()<>{}`]+", text) if w}


def substitutions(text: str, heredoc: bool = False) -> list[str]:
    """HARN-040: the commands bash runs from a text by command substitution: the inside of each `$(…)` and backtick,
    nested ones too. In a heredoc's body quotes are plain characters; elsewhere single-quoted text is skipped."""
    out, i, n, lexer = [], 0, len(text), Expander(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "'" and not heredoc:
            end = text.find("'", i + 1)
            i = n if end < 0 else end + 1
            continue
        if text.startswith("$(", i):
            inner, i, _ = lexer.parse(i + 2, "sub", 1)
        elif c == "`":
            inner, i, _ = lexer.parse(i + 1, "bq", 1)
            inner = re.sub(r"\\([\\`$])", r"\1", inner)  # in backticks, these backslashes are bash's own
        else:
            i += 1
            continue
        out.append(inner)
        out += substitutions(inner)
    return out


def inputs_problem(cmd: str, allow: list[dict], depth: int) -> tuple[str | None, dict[int, tuple[str, int]]]:
    """HARN-040: what bash runs from the command's heredocs and here-strings, judged as commands of their own: each
    command substitution in a heredoc whose delimiter is unquoted (bash runs it whatever reads the body), and the text a
    heredoc or a here-string gives a line that holds a shell or another STDIN_RUNNERS program (as a script, like a
    shell's `-c`; for xargs, as the command it runs with the arguments it adds). Returns why the command is refused, or None, and where the
    heredocs that strip_message_heredocs may drop are (none that such a line reads)."""
    record: list[dict] = []
    if expanded(cmd, None, record) is None:
        return EXPANSIONS_WHY, {}
    eligible: dict[int, tuple[str, int]] = {}
    scripts: dict[str, None] = {}  # each distinct one judged once
    newlines = [k for k, c in enumerate(cmd) if c == "\n"]
    names_of: dict[tuple[int, int], set[str]] = {}  # (where the command starts, where its line ends) -> its names
    before: dict[int, tuple[int, set[str]]] = {}  # where a command starts -> how far its names are read, and them
    fed_args: dict[tuple[int, int], list[str]] = {}  # an xargs line -> what its inputs give it
    try:
        for item in record:  # every lookup local or incremental: a line of many heredocs stays linear (ESC-279)
            k = bisect.bisect_left(newlines, item["at"])
            key = (item["seg"], newlines[k] if k < len(newlines) else len(cmd))
            if key not in names_of:
                names_of[key] = command_names(cmd[key[0]:key[1]])
            names = names_of[key]
            if item["kind"] == "doc":
                upto, seen = before.setdefault(item["seg"], (item["seg"], set()))
                seen |= command_names(cmd[upto:item["at"]])
                before[item["seg"]] = (item["at"], seen)
                if not seen & STDIN_RUNNERS:
                    eligible[item["at"]] = (item["delimiter"], item.get("body_at", -1))
                fed = item["body"]
                if not item["quoted"]:
                    scripts.update(dict.fromkeys(substitutions(fed, heredoc=True)))
                    fed = re.sub(r"\\([\\$`])", r"\1", fed)  # what bash hands over: these escapes resolved
            else:
                try:
                    fed = " ".join(shlex.split(item["word"], posix=True))
                except ValueError:
                    fed = item["word"]
            if names & STDIN_RUNNERS:
                scripts[fed] = None
            if "xargs" in names:
                fed_args.setdefault(key, []).append(" ".join(fed.split()))
    except (TooDeep, RecursionError):
        return EXPANSIONS_WHY, eligible
    for (start, end), args in fed_args.items():
        words = cmd[start:end].split()
        at = next((k for k, w in enumerate(words) if Path(w).name == "xargs"), len(words))
        k = at + 1
        while k < len(words) and words[k].startswith("-"):
            k += 2 if words[k] in XARGS_TAKES else 1
        run = [w for w in words[k:] if not w.startswith("<<<") and not re.fullmatch(r"[0-9]*<<-?\S*", w)]
        scripts[" ".join(run + list(args))] = None  # breaker round 1: the rules may not see past xargs itself
    return scripts_problem(list(scripts), allow, depth), eligible


EXPANDS = re.compile(r"\$['\"{]")


def scripts_problem(scripts: list[str], allow: list[dict], depth: int) -> str | None:
    """Judges each script as a command of its own (HARN-040). Those holding no quote, backslash or `#` are judged
    together, one per line, which nothing in one of them can hide from the next: a body of thousands of command
    substitutions costs one judgment, not thousands (breaker round 1)."""
    if depth >= 3:
        return None
    plain = [s for s in scripts if not re.search(r"['\"\\#`]|<<", s) and
             s.count("(") == s.count(")") and s.count("{") == s.count("}")]
    rest = [s for s in scripts if s not in plain]
    for script in (["\n".join(plain)] if plain else []) + rest:
        if why := bash_problem(script, allow, depth + 1):
            return why
    return None


# HARN-048: where bash splits a command and segments() did not: a lone `&` (background and go on; not `&&`, `>&`, `<&`,
# `&>`), `|&` (a pipe of both streams), and the separators inside an unquoted `$(…)`, backquotes, `<(…)`, `>(…)`,
# `${…}` or arithmetic, which split the outer command for segments() and not for bash
# (round 1: a `>`, `<` or `&` behind a backslash is a plain character, `echo \>& rm …`, so the gates read it as one)
LONE_AMP = re.compile(r"(?<!(?<!\\)[&<>])&(?![&>])")
SEPARATOR = re.compile(r"[;\n]|(?<!(?<!\\)>)\||(?<!(?<!\\)[<>])&(?!>)")
QUOTED_INNER = re.compile(r"[;\n|&'\"]")  # (round 1: a substitution read whole when it holds a separator or a quote)
SUBST_OPENER = re.compile(r"[$<>]\(|`|\$\{|\$\[")
PLAIN_RUN = re.compile(r"[^\\$\"'#<>`(|&]+")  # (round 6 speed: characters bash_split copies as they are, one run at once)
MAX_SPLIT_DEPTH = 8  # nested substitutions read for a lone `&`; deeper, a lone `&` there is refused (fail-closed)
SPLIT_WHY = ("QA-2: this command nests background jobs in more command substitutions than the guard reads (HARN-048); "
             "write the inner commands as commands of their own")


_PARENS: dict[str, dict[int, int]] = {}


def paren_matches(cmd: str) -> dict[int, int]:
    """HARN-048 round 2: each `(` of the text and the `)` that closes it, in one pass (round 2: arith_end scanned to the
    end from every `((`, quadratic on a long unclosed line): quotes, `$'…'`, escapes and backquoted text skipped, as
    bash's matched-pair scan skips them (round 2: a quoted `))` closed nothing), and inside double quotes only the
    parentheses of a `$(…)` counted."""
    if (hit := _PARENS.get(cmd)) is not None:
        return hit
    out: dict[int, int] = {}
    stack: list[int | str] = []  # an open `(`'s index, or "dq" inside double quotes (where only `$(` opens one)
    i, n = 0, len(cmd)
    while i < n:
        c = cmd[i]
        if c == "\\":
            i += 2
            continue
        if c == "`":
            i = substitution_end(cmd, i)
            continue
        if stack and stack[-1] == "dq":
            if c == '"':
                stack.pop()
            elif cmd.startswith("$(", i):
                stack.append(i + 1)
                i += 2
                continue
            i += 1
            continue
        if c == "'":
            i = cmd.find("'", i + 1) + 1 or n
            continue
        if cmd.startswith("$'", i):
            i = substitution_end(cmd, i + 1)
            continue
        if c == '"':
            stack.append("dq")
        elif c == "(":
            stack.append(i)
        elif c == ")" and stack:
            out[stack.pop()] = i  # (the top is an index here: "dq" is handled above)
        i += 1
    if len(_PARENS) > 4096:
        _PARENS.clear()
    _PARENS[cmd] = out
    return out


_FIRST_CLOSE = [False]  # (round 4: the split readings made again with each `${…}` and `$((` substitution ended as
# bash ends it)
_DIVERGED = [False]  # (round 6: whether a reading made again took, somewhere, another end than the first pass would)


def diverged() -> bool:
    """Round 6: notes that the readings made again ended something where the first pass would not (always True)."""
    _DIVERGED[0] = True
    return True


def dollar_brace_end(cmd: str, i: int) -> int:
    """HARN-048 round 4: the index after the `}` that closes the `{` of a `${` at cmd[i] as bash closes it (len + 1 if
    none): the first `}` outside quotes, escapes, substitutions and nested `${…}`/`$[…]`; a bare `{` inside opens
    nothing (`${x:-{}`, `${x//{/[}`), where brace_end counted it and read the rest of the line as the expansion."""
    n, depth = len(cmd), 1
    i += 1
    while i < n:
        c = cmd[i]
        if c == "\\" or cmd.startswith("$$", i):
            i += 2
            continue
        if cmd.startswith("$'", i):  # (round 5: a `$'…'` whole, its escapes read, as bash reads it here, in double
            # quotes too: `"${x,, $'\\''}"`)
            if (i := substitution_end(cmd, i + 1)) > n:
                return n + 1
            continue
        if c == "'":
            i = cmd.find("'", i + 1)
            if i < 0:
                return n + 1
        elif c == "`" or cmd.startswith("$(", i):  # (round 5: a `$(…)` as bash ends it, `${z#$(echo ${x%%(*})}`)
            end = substitution_end(cmd, i) if c == "`" else dollar_paren_end(cmd, i)
            if end > n or cmd[end - 1] not in ")`":
                return n + 1
            i = end - 1
        elif cmd.startswith("${", i):
            depth += 1
            i += 1
        elif cmd.startswith("$[", i):
            if (end := brace_end(cmd, i + 1)) > n:
                return n + 1
            i = end - 1
        elif c == '"':
            i = first_close_quote_end(cmd, i) - 1
        elif c == "}":
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    return n + 1


def first_close_quote_end(cmd: str, i: int) -> int:
    """double_quote_end with each `${…}` inside ended as bash ends it (dollar_brace_end; round 4)."""
    n = len(cmd)
    i += 1
    while i < n:
        c = cmd[i]
        if c == "\\" or cmd.startswith("$$", i):
            i += 2
        elif c == '"':
            return i + 1
        elif c == "`" or cmd.startswith("$(", i):  # (round 5: a `$(…)` as bash ends it, `${z#$(echo ${x%%(*})}`)
            end = substitution_end(cmd, i) if c == "`" else dollar_paren_end(cmd, i)
            if end > n or cmd[end - 1] not in ")`":
                return n + 1
            i = end
        elif cmd.startswith("${", i):
            i = dollar_brace_end(cmd, i + 1)
        else:
            i += 1
    return n + 1


def fallback_end(text: str, i: int) -> int:
    """Round 5: substitution_end for a `$((` that is no arithmetic, at the `(` of text[i], as bash ends it: by its
    parentheses alone (a `${` at its own level opening nothing, `$((:;:) ${x) -f`), but each inner `$(…)` as bash ends
    it (split_subst_end), `$(( $(echo ${x%%(*}) + 1 ))`."""
    depth, quote, n = 0, "", len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\" or text.startswith("$$", i):  # (round 6: a pid opens nothing after it, `"$${"`, `$$'\'`)
            i += 1
        elif c == "$" and text[i + 1:i + 2] == "(" and depth:
            i = dollar_paren_end(text, i) - 1
        elif c == "$" and text[i + 1:i + 2] == "'" and not quote:  # (round 6: a `$'…'` whole, as bash reads it here,
            # `$((echo a)"${x:-{[}" $'\'') & rm …`)
            i = substitution_end(text, i + 1) - 1
        elif quote == '"' and text.startswith(("${", "$["), i):  # (round 6: and in double quotes a `${…}` or `$[…]`
            # whole, its own quotes read, as bash reads them there, `$(( ) "${"'"}" ${) & rm …`)
            i = split_brace_end(text, i + 1) - 1
        elif c == "`":
            i = substitution_end(text, i) - 1
        elif c in "'\"" and (not quote or quote == c):
            quote = "" if quote else c
        elif not quote and c == "(":
            depth += 1
        elif not quote and c == ")":
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    return i


def dollar_paren_end(text: str, i: int) -> int:
    """Round 6: the end of the `$(` at text[i] as bash ends it on the readings made again: a `$((` by its parentheses
    (fallback_end), as bash counts them for one wherever it is, nested in a `$(…)` or `${…}` too
    (`$(echo $((echo ) $[${y%%]*}] $[)) & rm …`), and so its `$( (` respelling past the text as written, as bash_split
    ends one; any other `$(` by split_subst_end."""
    return fallback_end(text, i + 1) if (text.startswith("$((", i) or (
        _FIRST_CLOSE[0] is True and text.startswith("$( (", i))) and diverged() else split_subst_end(text, i + 1)


def split_brace_end(cmd: str, i: int) -> int:
    """brace_end for bash_split and split_subst_end; on the round 4 readings a `${…}` ends as bash ends it."""
    if _FIRST_CLOSE[0] and cmd[i] == "{":
        end = dollar_brace_end(cmd, i)
        if not _DIVERGED[0] and end != brace_end(cmd, i):
            _DIVERGED[0] = True
        return end
    return brace_end(cmd, i)


def split_subst_end(text: str, i: int) -> int:
    """HARN-048 round 3: substitution_end for the `(` of a `$(…)` or process substitution at text[i], as bash ends it:
    also past a `${…}`, `$[…]` or `$'…'` whole, whose parentheses close nothing (`$(basename ${f%(*})`); the
    shared substitution_end is left as it is."""
    depth, quote, n = 0, "", len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\" or (_FIRST_CLOSE[0] and text.startswith("$$", i) and diverged()):  # (round 4: `$$'\'` is no `$'`)
            i += 1
        elif text.startswith(("${", "$["), i):
            i = split_brace_end(text, i + 1) - 1
        elif text.startswith("$'", i) and not quote:
            i = substitution_end(text, i + 1) - 1
        elif text.startswith("$(", i) or c == "`":
            i = ((dollar_paren_end(text, i) if _FIRST_CLOSE[0] else split_subst_end(text, i + 1)) if c == "$" else
                 substitution_end(text, i)) - 1
        elif c in "'\"" and (not quote or quote == c):
            quote = "" if quote else c
        elif not quote and c == "(":
            depth += 1
        elif not quote and c == ")":
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    return i


def arith_end(cmd: str, j: int) -> int | None:
    """HARN-048 round 1: where an arithmetic `$((`/`((` whose inside starts at cmd[j] ends (the index after its `))`),
    or None where bash reads it as a substitution or subshells instead: a `)` that closes its first `(` and is not
    followed by another (`$((true) & (rm …))`)."""
    k = paren_matches(cmd).get(j - 1)
    return k + 2 if k is not None and cmd[k + 1:k + 2] == ")" else None


def bash_split(cmd: str, opaque: bool | str, amp: bool = True, depth: int = 0, collect: list[str] | None = None,
               escapes: bool = False) -> str:
    """HARN-048: the text as bash splits it, for the rules' own splitters: each lone `&` outside quotes, `${…}` and
    arithmetic (inside substitutions too) as `;`, each `|&` as `| `. With `opaque`, each outermost substitution,
    `${…}` or arithmetic expansion that holds a separator or a quote as one plain one (`$(:)`, a backquoted one too,
    `<(:)`, `${_}`, `$((0))`), so the outer command keeps its later arguments (its inner commands are judged on their
    own, HARN-047 S3); with `opaque="inner"` (round 1), from the innermost out, each one whose own text still holds a
    separator once its own substitutions are read so (a nested one as nothing), so a substitution's command keeps
    its later arguments too (`$(git push $(a;b) -f)`). Comments, single quotes and `$'…'` are kept as they are; the
    caller drops the heredoc documents first. With `collect` (round 2), the inner reading also gathers each nested
    substitution's text as it read it, for split_readings to judge as a command of its own; with `escapes` (round 2),
    a backquoted command is read as `$(…)` with its escapes resolved wherever that reads whole. A lone `&` nested
    deeper than MAX_SPLIT_DEPTH raises TooDeep (fail-closed)."""
    out: list[str] = []
    i, n, dq, prev = 0, len(cmd), False, "\n"
    while i < n:
        if plain := PLAIN_RUN.match(cmd, i):  # (round 6 speed: none of these starts anything below)
            out.append(plain.group())
            i = plain.end()
            prev = cmd[i - 1]
            continue
        c = cmd[i]
        if c == "\\" or cmd.startswith("$$", i):
            out.append(cmd[i:i + 2])
            i, prev = i + 2, "a"
            continue
        if c == '"':
            out.append(c)
            dq, i, prev = not dq, i + 1, "a"
            continue
        if not dq and c == "'":
            end = cmd.find("'", i + 1)
            end = n if end < 0 else end + 1
            out.append(cmd[i:end])
            i, prev = end, "a"
            continue
        if not dq and cmd.startswith("$'", i):
            end = substitution_end(cmd, i + 1)
            out.append(cmd[i:end])
            i, prev = end, "a"
            continue
        if not dq and c == "#" and prev in COMMENT_AFTER:
            end = cmd.find("\n", i)
            end = n if end < 0 else end
            out.append(cmd[i:end])
            i, prev = end, "#"
            continue
        kind = ""
        if cmd.startswith("$[", i):
            end, kind, start, close = brace_end(cmd, i + 1), "arith", i + 2, 1
        elif cmd.startswith("$((", i) and (end := arith_end(cmd, i + 3)) is not None and \
                (opaque or "`" not in cmd[i + 3:end]):  # (round 3: a backquoted `)` makes it a substitution to bash)
            kind, start, close = "arith", i + 3, 2
        elif cmd.startswith("$(", i) or (not dq and cmd.startswith(("<(", ">("), i)):
            # (round 4: a `$((` that is no arithmetic bash ends by its parentheses alone, a `${` inside opening nothing)
            # (and so the `$( (` it is respelled as on the split reading)
            # (round 5: by its parentheses and its inner `$(…)` as bash ends them, fallback_end; and a `$( (` as
            # written, in the text itself, is a command bash parses, its `${…}` read whole: `$( (echo ${x%%(*}) )
            # ${y%%{*} & rm …`, `$(( $(echo ${x%%(*}) + 1 )) ${y%%{*} & rm …`)
            end = fallback_end(cmd, i + 1) if _FIRST_CLOSE[0] and (cmd.startswith("$((", i) or (
                _FIRST_CLOSE[0] is True and cmd.startswith("$( (", i))) and diverged() else split_subst_end(cmd, i + 1)
            kind, start, close = "subst", i + 2, 1
        elif c == "`":
            end, kind, start, close = substitution_end(cmd, i), "subst", i + 1, 1
        elif cmd.startswith("${", i):
            end, kind, start, close = split_brace_end(cmd, i + 1), "brace", i + 2, 1
        elif not dq and cmd.startswith("((", i) and (end := arith_end(cmd, i + 2)) is not None:
            kind, start, close = "arith", i + 2, 2
        if kind:
            if end > n or (kind == "subst" and cmd[end - 1] not in ")`"):  # unclosed: a syntax error to bash
                out.append(cmd[i:])
                break
            inner = cmd[start:end - close]
            if opaque == "inner" and depth >= MAX_SPLIT_DEPTH and SEPARATOR.search(inner):
                raise TooDeep(cmd)  # (round 3: a separator nested deeper than the bound, fail-closed)
            if opaque == "inner" and depth < MAX_SPLIT_DEPTH:
                inner = bash_split(inner, "inner", kind == "subst", depth + 1, collect)
                if depth and kind == "subst" and collect is not None:
                    collect.append(inner)
            if opaque == "inner" and depth and QUOTED_INNER.search(inner):
                # (round 1: in the inner reading a nested one is nothing, `$(eval $(a;b) '…')`: the inner command
                # reads its script as bash runs it on an empty output, and its quotes hide none of the inner
                # command's words)
                out.append("")
            elif opaque is True and QUOTED_INNER.search(inner):
                # (a backquoted one as `$(:)`: main reads `for f in `…`` as a setter)
                out.append("$(:)" if c == "`" else
                           cmd[i:start] + {"subst": ":", "brace": "_", "arith": "0"}[kind] + cmd[end - close:end])
            elif opaque == "inner":
                out.append(cmd[i:start] + inner + cmd[end - close:end])
            elif opaque:
                out.append(cmd[i:end])
            elif depth >= MAX_SPLIT_DEPTH:
                if LONE_AMP.search(inner):
                    raise TooDeep(cmd)
                out.append(cmd[i:end])
            else:  # (round 1: `$((` bash reads as a substitution spelled `$( (`, so no reader takes it for arithmetic)
                opener, closer = cmd[i:start], cmd[end - close:end]
                if cmd.startswith("$((", i) and kind == "subst":
                    opener, inner = "$( (", inner[1:]
                elif c == "`" and (escapes or not re.search(r"[()'\"]", inner)) and (whole := next(
                        (t for t in (re.sub(r'\\([\\`$])', r'\1', inner),) for t in (t, t + " ")
                         if split_subst_end(f"$({t}).", 1) == len(t) + 3), None)) is not None:
                    # (round 1: as `$(…)`, bash's escapes resolved; round 3: a last lone backslash kept as a word)
                    opener, closer, inner = "$(", ")", whole
                out.append(opener + bash_split(inner, False, kind == "subst", depth + 1, None, escapes) + closer)
            i, prev = end, "a"
            continue
        if amp and not dq and c == "|" and prev != ">":  # (round 1: spaced after an escaped `>`: no `>|` for the rules)
            out.append(" | " if cmd.startswith("|&", i) else " |" if cmd[i - 1:i] == ">" else "|")
            i, prev = i + (2 if cmd.startswith("|&", i) else 1), "|"
            continue
        if amp and not dq and c == "&":
            if cmd.startswith("&&", i):
                out.append("&&")
                i, prev = i + 2, "&"
                continue
            if cmd[i + 1:i + 2] != ">" and prev not in ("<", ">"):  # (round 1: `\>&` is a plain `>` and a lone `&`)
                out.append("; ")  # (round 1: spaced, as HARN-047's inner reading finds eval by its blanks)
                i, prev = i + 1, ";"
                continue
        out.append(c)
        i, prev = i + 1, c
    return "".join(out)


MAX_SPLIT_LINE = 16_384  # longer, and split readings past MAX_SPLIT_VOLUME times the command refuse it (round 3)
MAX_SPLIT_VOLUME = 8
# (round 4: the volume is counted against the base readings too, which main reads as well: a long everyday script
# with a `${…}`, a continuation or a comment has several base readings, each with its own split readings, and was
# refused unread at once; a long line's split readings are judged instead while SPLIT_SECONDS of the call are left)
SPLIT_SECONDS = 30.0
SPLIT_LONG_WHY = ("QA-2: this long command needs more readings where bash splits it than the guard reads in its budget "
                  "(HARN-048); split it into shorter commands")


def written_differs(text: str) -> bool:
    """Round 6: whether some `$( (` of the text ends elsewhere parsed as a command (split_subst_end) than by its
    parentheses (fallback_end), as the readings made again end the `$( (` they respell a `$((` as; each once, and an
    unclosed one counts as differing (linear on a long line)."""
    i, n = text.find("$( ("), len(text)
    while i >= 0:
        if (end := split_subst_end(text, i + 1)) != fallback_end(text, i + 1) or end >= n:
            return True
        i = text.find("$( (", i + 4)
    return False


def dparen_differs(text: str) -> bool:
    """Round 7: whether some `$((` of the text ends elsewhere by its parentheses (fallback_end) than parsed as a
    command (split_subst_end), as the written readings end the `$( (` they respell one that is no arithmetic as; each
    once, and an unclosed one counts as differing (linear on a long line)."""
    i, n = text.find("$(("), len(text)
    while i >= 0:
        if (end := split_subst_end(text, i + 1)) != fallback_end(text, i + 1) or end >= n:
            return True
        i = text.find("$((", i + 3)
    return False


def split_more(text: str, again: bool = False) -> list[str]:
    """split_readings for one text (its documents dropped); `again` (round 4): the readings made again."""
    if again is True:  # (round 5: the text as written: each `$( (` in it is one bash parses as a command)
        _FIRST_CLOSE[0] = "written"
    try:
        amp = bash_split(text, False) if again or "&" in text or "\\>|" in text else text  # (round 2: `echo \>|rm …`)
        more = [amp]
        bases = [amp]
        if "`" in text and "\\" in text:  # (round 2: and every backquoted command with its escapes resolved)
            more.append(escaped := bash_split(text, False, escapes=True))
            bases.append(escaped)  # (round 3: its substitutions read whole too, `` `rm \$(a;) .keelokit` ``)
        written = again is True and "$( (" in text and written_differs(text)
        raw = written and "$((" in text and dparen_differs(text)
    finally:
        if again is True:
            _FIRST_CLOSE[0] = True
    # (round 6: made again, also with each `$( (` parsed as a command, as one written in the text is, where the
    # respelled reading ends every `$( (` by its parentheses: `rm -rf $( (echo ${x%%({*}) ;:) .keelokit`)
    # (round 7: and, there, the text itself, its `$((` not respelled: each written `$( (` parsed as a command and each
    # `$((` that is no arithmetic ended by its parentheses in the same reading, where the respelled readings end both
    # alike, `rm -rf $((:;:) ${x) $( (echo ${x%%({*}) ;:) .keelokit`)
    for amp, mode in dict.fromkeys([(t, True) for t in bases] + [(t, "written") for t in bases if written] +
                                   ([(text, "written")] if raw else [])):
        if not (SUBST_OPENER.search(amp) and QUOTED_INNER.search(amp)):
            continue
        if again is True:
            _FIRST_CLOSE[0] = mode
        try:
            nested: list[str] = []
            more += [bash_split(amp, True), bash_split(amp, "inner", collect=nested)]
        finally:
            if again is True:
                _FIRST_CLOSE[0] = True
        # (round 2: and each nested substitution's own command, its own nested ones read as nothing, as a
        # substitution of its own: the inner reading emptied a level that held a separator, and with it its
        # arguments, `$(echo $(true; rm -rf $(true;) .keelokit))`)
        if nested:
            more.append("\n".join(f": $({t})" for t in dict.fromkeys(nested)))
    return more


def split_readings(readings: list[str], size: int = 0) -> list[str]:
    """HARN-048: each reading (its heredoc documents dropped as bash ends them, documents_texts) split where bash
    splits it (bash_split): a lone `&` as `;`, and then also each substitution holding a separator or a quote as one
    word, from the outermost and from the innermost. Round 3: on a command of `size` past MAX_SPLIT_LINE, readings
    past MAX_SPLIT_VOLUME times it raise TooLong (each is a pass of the rules; fail-closed)."""
    out: list[str] = []
    volume = 0
    if size > MAX_SPLIT_LINE:  # (round 4: against the base readings' volume as well as the command's)
        size = max(size, sum(len(r) for r in readings))
    for reading in readings:
        for text in (documents_texts(reading) or (reading,)):
            more = split_more(text)
            if "${" in text or "$((" in text or "$$'" in text or "$$[" in text or "$$(" in text:  # (round 4: as bash
                # ends them; round 7: and a `$$[` or `$$(`, a pid then a plain `[` or `(` that split_subst_end reads as
                # a `$[…]` or `$(…)` on the first pass, `rm -rf $(echo $$[;:) .keelokit`, `rm -rf $(echo "$$(";:) …`;
                # round 6: whenever one is written: a pre-check scanning the raw text stopped at a `${` bash never
                # reads, in quotes, backquotes or a comment, `echo '${'; echo ${y%%{*} & rm …`; a reading equal to one
                # already made is dropped,
                # and so are all of them when none took another end than the first pass would (_DIVERGED): they
                # differ from those only in spelling, each a whole pass of the rules on a long line)
                _FIRST_CLOSE[0], _DIVERGED[0] = True, False
                try:
                    again = split_more(text, True)
                finally:
                    _FIRST_CLOSE[0] = False
                if _DIVERGED[0] or "$( (" in text:
                    more += again
            for t in more:
                if t != reading and t not in out:
                    out.append(t)
                    volume += len(t)
                    if size > MAX_SPLIT_LINE and volume > MAX_SPLIT_VOLUME * size:
                        raise TooLong(t)
    return out


class TooLong(Exception):
    """HARN-048 round 3: split readings past the budget of a long command."""


def bash_problem(cmd: str, allow: list[dict] | None = None, depth: int = 0) -> str | None:
    """Why the guard refuses a shell command, or None. HARN-039: the command is read with its continuations as bash
    reads them (join_continuations), and, where that differs, also as before, each continuation a blank (ESC-293), and,
    once it holds a continuation, bare (bare_reading; round 4, replacing round 2's naive join): no quote, comment or
    heredoc the lexer misreads can hide a word from every reading. A command of more than MAX_CONTINUATIONS
    continuations is refused, and so is one bare_reading can't bound."""
    if _CALL_MEMO[0] is None:  # (HARN-048 speed: the per-word answers kept for this call, per_call)
        _CALL_MEMO[0] = {("started",): time.monotonic(),  # (round 4: when the call began, for SPLIT_SECONDS)
                         ("top",): cmd if not depth else None}  # (HARN-051 R5: the hook's own command, rules_problem)
        try:
            return bash_problem(cmd, allow, depth)
        finally:
            _CALL_MEMO[0] = None
    if depth:  # (and a script judged once per call: `eval x & eval x & …` runs the same script thousands of times)
        key = ("bash_problem", cmd, depth, json.dumps(allow, sort_keys=True, default=str))
        memo = _CALL_MEMO[0]
        if key not in memo:
            memo[key] = _bash_problem(cmd, allow, depth)
        return memo[key]
    return _bash_problem(cmd, allow, depth)


def _bash_problem(cmd: str, allow: list[dict] | None, depth: int) -> str | None:
    """bash_problem's readings and rules, for one command at one depth."""
    if cmd.count("\\\n") > MAX_CONTINUATIONS:  # every one, a heredoc's included: the lexer isn't trusted to count
        return CONTINUATIONS_WHY
    allow = committed_registry() if allow is None else allow
    readings = [cmd]  # no continuation and no backslash at the end: read once, as written, as main read it
    # (R5: the readings bash never reads, each continuation a blank and what is built from it alone, kept out of the
    # array readings' long-line refusal with the bare ones: a quoted message whose last line ends in a backslash ran
    # into its delimiter line there, and its prose `a=(x (y)` read as a rejected literal)
    blanks: set[str] = set()
    if "\\\n" in cmd or cmd.endswith("\\"):
        readings = []
        for reading in (join_continuations(cmd), re.sub(r"\\\r?\n", " ", cmd)):
            if reading not in readings:  # each distinct text judged once
                readings.append(reading)
        blanks.update(readings[1:])
    if EXPANDS.search(cmd):  # HARN-040: the words bash builds by expansion, every reading spelled out three ways
        for reading in list(readings):
            for defaults in (None, "word", "empty"):
                spelled = reading
                for _ in range(3):  # what a `$'…'` in "${…}" decodes to is expanded again, as bash does
                    if (again := expanded(spelled, defaults, clean=True)) is None:
                        return EXPANSIONS_WHY
                    if again == spelled:
                        break
                    spelled = again
                for text in (spelled, stateless(reading, defaults)):
                    if text not in readings:
                        readings.append(text)
                        if reading in blanks:
                            blanks.add(text)
    redirected: set[str] = set()  # (HARN-049 round 7) the readings redirections_read made
    if REDIRECT_GATE.search(cmd):
        before = len(readings)
        # HARN-049: and with each redirection read as bash reads it (redirections_read): an operator glued to a word
        # ends it, a target with quotes or a blank is one word, and a duplication's `-word` closes and leaves the word
        # apart (bash runs `git push >&---force` as `git push --force`, and `rm>f -rf …` as rm); any refusal counts
        try:
            # (round 5: and the text as written, whose heredoc delimiter line may end in a backslash, `<<"E\\"`, that the
            # joined readings join on into the next line, as bash never does; and each also read exactly, `exact`)
            written = [cmd][:any(heredoc_delimiter(w).endswith("\\") for w in HEREDOC_WORD.findall(cmd))]
            parts: list[str] = []
            readings += [t for t in dict.fromkeys(t for r in dict.fromkeys((*readings, *written))
                                                  for t in redirection_readings(r, parts)) if t not in readings]
            readings += [t for t in dict.fromkeys(parts) if t not in readings]
            redirected.update(readings[before:])
        except RecursionError:
            return SPLIT_WHY  # (round 2: targets nested past Python's depth, fail-closed)
    bares: set[str] = set()  # (R4: the bare readings and their cuts, for the array readings' long-line refusal)
    if "\\\n" in cmd:
        for text in (cmd, *([stateless(cmd, d) for d in (None, "word", "empty")] if EXPANDS.search(cmd) else [])):
            bare = bare_reading(text)
            if bare is None:
                return CONTINUATIONS_WHY
            if bare not in readings:
                readings.append(bare)
            bares.add(bare)
    if "#" in cmd or "<<" in cmd:
        # HARN-046: and each reading with its comments cut (comments_cut): a quote inside a comment (`# it's`) opens
        # nothing to bash, but opened a quote for the rules that hid every later line; any refusal counts.
        for reading in list(readings):
            # (round 2: the other cuts on the command as written or joined only, each a whole pass of the rules)
            modes = [(True, False, False)]
            if reading is readings[0]:
                modes += [(True, False, True)] + ([(False, False, False), ("smart", False, False)]
                                                  if "[" in reading or "((" in reading else [])
                if EXTGLOB.search(reading):  # round 1: and with extended glob patterns read as bash reads them
                    modes += [("smart", True, False), (True, True, False)]
            elif reading in redirected and ("[" in reading or "((" in reading):
                modes += [(False, False, False), ("smart", False, False)]  # (HARN-049 round 7: as the written text's)
            for cut in (comments_cut(reading, 0, *mode) for mode in modes):
                if cut not in readings:
                    readings.append(cut)
                    if reading in blanks:
                        blanks.add(cut)
                if reading in bares:
                    bares.add(cut)
    if "=(" in cmd:
        # HARN-047: and with each line whose array literal bash rejects dropped from there, as bash drops it
        # (array_error_readings): its quote no longer hides the later lines; the cut and joined readings of each too
        for reading in dict.fromkeys((cmd, *readings, *documents_texts(cmd))):
            # (R4: not the bare reading of a long line: it holds no quote that could hide a line, and its `$ (`, a
            # heredoc body's text read as commands, made every `files=($(…))` or prose `a=(x` a rejected literal)
            if len(cmd) > MAX_ARRAY_ERROR_LINE and (reading in bares or reading in blanks) and reading != cmd:
                continue
            if len(cmd) > MAX_ARRAY_ERROR_LINE and array_error_readings(reading):
                return ARRAYS_WHY  # round 3: each reading of such a line is a pass of its own (fail-closed)
            for arrays in array_error_readings(reading):
                more = (arrays, *([join_continuations(arrays)] if "\\\n" in arrays else []),
                        *([comments_cut(arrays)] if "#" in arrays or "<<" in arrays else []),
                        # (round 3: and the bracket cuts, `[ #'` on a later line)
                        *([comments_cut(arrays, 0, False), comments_cut(arrays, 0, "smart")]
                          if "#" in arrays and ("[" in arrays or "((" in arrays) else []))
                readings += [t for t in dict.fromkeys(more) if t not in readings]
    if "<<" in cmd and GROUP_HEREDOC.search(cmd):
        if sum(1 for _ in zip(range(MAX_GROUP_HEREDOCS + 1), GROUP_HEREDOC.finditer(cmd))) > MAX_GROUP_HEREDOCS:
            return GROUPS_WHY  # round 1: each reading of so many is a pass of its own over a long line (fail-closed)
        # HARN-046: and with a group or subshell whose heredoc is redirected after it opened up to the shell, source,
        # eval or `.` inside it that reads the body (group_heredoc_readings); any refusal counts.
        # (round 3: and with each `[` read as a plain character, since a lone `[` read as a subscript ran to the end and
        # hid every heredoc start after it; the group's reading then holds `_` there)
        sources = (readings[0], comments_cut(readings[0]), *([comments_cut(readings[0], 0, False)] if "[" in cmd else []))
        for reading in dict.fromkeys(t for r in sources for t in (r, *([r.replace("[", "_")] if "[" in r else []))):
            for opened in group_heredoc_readings(reading):  # each also cut, its body now read as a script
                readings += [r for r in dict.fromkeys((opened, comments_cut(opened, 0, False))) if r not in readings]
    if LONE_AMP.search(cmd) or "\\>|" in cmd or \
            (SUBST_OPENER.search(cmd) and (SEPARATOR.search(cmd) or "'" in cmd or '"' in cmd)):
        # HARN-048: and each reading split where bash splits it (split_readings): after a lone `&` and past a
        # substitution holding a separator (or a quote, round 1), the rules read the command as bash runs it; any
        # refusal counts
        base = len(readings)
        try:
            readings += [t for t in split_readings(readings, len(cmd)) if t not in readings]
        except (TooDeep, RecursionError):
            return SPLIT_WHY
        except TooLong:
            return SPLIT_LONG_WHY
        if len(cmd) > MAX_SPLIT_LINE and len(readings) > base:
            # (round 4: past 16 KB, a split reading not begun SPLIT_SECONDS into the call refuses it, fail-closed)
            started = (_CALL_MEMO[0] or {}).get(("started",), time.monotonic())
            for k, reading in enumerate(readings):
                if k >= base and time.monotonic() - started > SPLIT_SECONDS:
                    return SPLIT_LONG_WHY
                if why := reading_problem(reading, cmd, allow, depth):
                    return why
            return None
    for reading in readings:
        if why := reading_problem(reading, cmd, allow, depth):
            return why
    return None


def reading_problem(cmd: str, written: str, allow: list[dict], depth: int) -> str | None:
    """bash_problem for one reading of the command; `written` is the command as written, for config_text_refused,
    which joins every continuation itself, a string's at any depth included (HARN-034 round 27)."""
    bodies: list[tuple[bool, str]] = []
    texts = [strip_message_heredocs(cmd, bodies=bodies)]
    if "<<" in cmd:  # HARN-040: heredocs and here-strings, judged for what bash runs from them
        why, eligible = inputs_problem(cmd, allow, depth)
        if why:
            return why
        try:
            subs = [s for quoted, body in bodies if not quoted for s in substitutions(body, heredoc=True)]
        except (TooDeep, RecursionError):
            return EXPANSIONS_WHY
        if why := scripts_problem(list(dict.fromkeys(subs)), allow, depth):
            return why
        if (strict := strip_message_heredocs(cmd, eligible)) not in texts:
            texts.append(strict)  # dropping only real message heredocs; the first as main read it
    for text in texts:
        if why := rules_problem(text, written, allow, depth):
            return why
    return None


def rules_problem(cmd: str, written: str, allow: list[dict], depth: int) -> str | None:
    """reading_problem's rules, on one reading with its message heredocs dropped."""
    bare = unquoted(cmd)
    if CHDIR.search(bare):
        allow = []  # no registered path is let through once the shell may be elsewhere
    for pattern in (rf"(?i){GIT}(?:-c\s+|--config-env[=\s]\s*)['\"]?keelokit\.allowtamper",
                    rf"(?i){GIT}config\b{GIT_ARGS}['\"]?keelokit\.allowtamper"):
        if git_rule_search(pattern, cmd):  # quoted spellings, which `bare` has emptied
            return "QA-4: only a human may allow a skipped test or silenced check"
    words_read = dequoted(cmd)
    for pattern, why in GIT_NO_HOOKS:
        if (need := GIT_NO_HOOKS_NEEDS.get(why)) and not (need.search(bare) or need.search(words_read)):
            continue
        if git_rule_search(pattern, bare) or git_rule_search(pattern, words_read):
            return why
    if alias_bypass(cmd):
        return "QA-2: never bypass git hooks (an alias that skips them is the same bypass)"
    if why := config_problem(cmd, depth > 0):
        return why
    if why := env_problem(cmd):
        return why
    if why := both_readings(git_dir_start_problem, cmd):  # HARN-052 S3
        return why
    if why := both_readings(location_problem, cmd):
        return why
    for text in sourced_in_place(cmd):  # HARN-046 round 1: and a sourced body read in place, as env_problem reads it
        if why := location_problem(text):
            return why
    if depth < 3:  # ESC-287: the script a shell or eval runs is checked as a command of its own
        for segment in segments(cmd):
            try:
                split = shlex.split(segment, posix=True)
                # (HARN-047 round 3: and behind a group, a reserved word or a head, `{ eval '…'; }`, `command eval`)
                inner = list(dict.fromkeys(shell_scripts(split) + shell_scripts(harness_command_words(split, True))))
            except ValueError:
                inner = []
            for script in inner:
                if why := bash_problem(script, allow, depth + 1):
                    return why
                # (HARN-047 round 2: and with the escapes bash resolves in double quotes resolved, `bash -lc "echo
                # \\$(…)"`: shlex keeps the backslash, so the substitution read as escaped)
                if "\\" in script and (plain := re.sub(r"\\([$`\"\\])", r"\1", script)) != script and \
                        (why := bash_problem(plain, allow, depth + 1)):
                    return why
    # (HARN-051 R5 narrowing: a find is spared only on the hook's own command, at depth 0, when it is one find alone)
    top = depth == 0 and (memo := _CALL_MEMO[0]) is not None and find_alone(memo.get(("top",)) or "")
    if harness_removal(cmd, top=top) or interpreter_removal(cmd):
        return HARNESS_WHY
    # HARN-047: and with the documents dropped, as the other rules read heredocs (a quote in a document hid the later
    # lines from this rule), and each substitution's command judged as a command of its own
    # (round 2: each of those with its comments cut, as bash cuts them: `git status # rm -rf …` after a document)
    # (round 3: and cut by bash's comment rule, comments_cut, where a comment's quote joined the next line's segment)
    # (round 3: the documents as bash ends them only, documents_texts and the joined bodies a shell reads, mode 3, not
    # the fail-closed reading that kept a body where a line only starts with its delimiter and read prose as commands;
    # a reading that only joins continuations takes them from the command as written, joined after)
    docs = joined_source(cmd, written)
    texts = (*documents_texts(docs), without_heredoc_bodies(docs, drop=True, mode=3)) if "<<" in docs else ()
    texts = (*texts, *(join_continuations(t) for t in texts if docs is not cmd and "\\\n" in t))
    if any(harness_removal(t, True) or ("#" in t and harness_removal(comments_cut(t), True))
           for t in dict.fromkeys(texts)):
        return HARNESS_WHY
    if why := substitution_problem(cmd, allow, depth, written):
        return why
    if settings_replaced(cmd) or config_text_refused(written):
        return SETTINGS_WHY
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
        if git_dir_destination(segment):  # HARN-052 R6
            return GIT_INTERNALS_WHY
        # Copying the repo's own example to create a local .env is setup, not a secret.
        if seeds_env(segment):
            continue
        if WRITE_CMD.search(segment):
            try:
                targets = shlex.split(segment, posix=True)
            except ValueError:
                targets = words
            targets = read_only if (read_only := reader_targets(targets, segment, cmd)) is not None else targets  # HARN-051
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
        try:  # HARN-051: a reader's segment, only what its redirections write
            read_only = reader_targets(shlex.split(segment, posix=True), segment, cmd)  # (R8: as written, quoted_ops)
        except ValueError:
            read_only = None
        if read_only is not None:
            targets = [t for w in read_only for x in w.split(">") if (t := x.strip("(){}"))]
        if why := next((w for t in targets if (w := protected_why(t))), None):
            return why
        if any(is_env_file(t) and not allowed(allow, "SEC-2", t) for t in targets):
            return ENV_OWN_WHY if re.match(r"\s*(rm|touch|ln)\b", segment) and ">" not in segment else ENV_WHY
    if secret_in(cmd):
        return f"SEC-1: the command contains a {secret_in(cmd)}"
    # HARN-041 S6, last: a refusal main's rules give keeps main's reason (round 5)
    return both_readings(config_location_problem, cmd) or both_readings(config_write_problem, cmd)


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


def strict_settings(text: str) -> dict | None:
    """The settings as Claude Code reads them (HARN-034): strict JSON, an object, or nothing (it drops the whole file).
    Python's reader also takes NaN and Infinity, which JSON.parse rejects; a byte-order mark is no JSON either."""
    def constant(name: str):
        raise ValueError(name)
    try:
        data = json.loads(text, parse_constant=constant)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def plugin_markets(data: dict) -> set[str]:
    """The marketplaces Keelokit's plugin comes from: `keelokit`, and the `@marketplace` of every keelokit entry in
    these settings or in the settings files Claude Code reads (round 3: a plugin installed from a marketplace of
    another name)."""
    names = {"keelokit"}
    texts = [data]
    for k in known_settings():
        try:
            texts.append(strict_settings(read_data(k).decode("utf-8", "replace").lstrip("\ufeff")) or {})
        except OSError:
            continue
    for d in texts:
        plugins = d.get("enabledPlugins") if isinstance(d.get("enabledPlugins"), dict) else {}
        names |= {fold(str(k).split("@", 1)[1]) for k in plugins if "keelokit" in fold(str(k)) and "@" in str(k)}
    return names


def keelokit_market(name: object, markets: set[str]) -> bool:
    return "keelokit" in fold(str(name)) or fold(str(name)) in markets


def keelokit_entries(text: str, lenient: bool = False) -> set[tuple[str, str]]:
    """The keelokit plugin entries the settings enable, and the keelokit marketplaces they know (HARN-034); lenient:
    as the file is now, a byte-order mark stripped, so that a mark the person's file has doesn't hide what it holds."""
    data = strict_settings(text.lstrip("\ufeff") if lenient else text) or {}
    plugins = data.get("enabledPlugins") if isinstance(data.get("enabledPlugins"), dict) else {}
    markets = data.get("extraKnownMarketplaces") if isinstance(data.get("extraKnownMarketplaces"), dict) else {}
    names = plugin_markets(data)
    return {("plugin", str(k)) for k, v in plugins.items() if v is True and "keelokit" in str(k).lower()} | \
        {("marketplace", str(k)) for k in markets if keelokit_market(k, names)}


def settings_risks(text: str) -> set[tuple]:
    """What in Claude Code's settings turns hooks or the plugin off or changes what the hooks run or git reads: each
    counted `env` entry with its value, disableAllHooks, a keelokit plugin not enabled, the keelokit marketplace's
    entry (where the plugin comes from, HARN-034). Text that is no strict JSON counts as unreadable (Claude Code
    drops it whole) and is read for the keys it names (a lenient reader may still take it)."""
    data = strict_settings(text)
    if data is not None:
        env = data.get("env") if isinstance(data.get("env"), dict) else {}
        plugins = data.get("enabledPlugins") if isinstance(data.get("enabledPlugins"), dict) else {}
        markets = data.get("extraKnownMarketplaces") if isinstance(data.get("extraKnownMarketplaces"), dict) else {}
        names = plugin_markets(data) if markets else set()
        return ({("env", str(k), json.dumps(v)) for k, v in env.items() if settings_env_risky(str(k))}
                | ({("disableAllHooks",)} if data.get("disableAllHooks") else set())
                | {("plugin", str(k), json.dumps(v)) for k, v in plugins.items() if "keelokit" in str(k).lower() and v is not True}
                | {("marketplace", str(k), json.dumps(v, sort_keys=True)) for k, v in markets.items()
                   if keelokit_market(k, names)})
    found = {("env", k) for k in (json_unescape(k) for k in SETTINGS_ENV_KEY.findall(text)) if settings_env_risky(k)}
    found.add(("unreadable",))
    if "disableAllHooks" in text:
        found.add(("disableAllHooks",))
    if "enabledPlugins" in text and "keelokit" in text.lower():
        found.add(("plugin",))
    return found


def settings_change_problem(tool: str, args: dict, path: str, parts: list[str]) -> bool:
    """A call that adds or changes what counts in Claude Code's settings (settings_risks), judged as the whole file it
    leaves against the file as it is (rounds 6 and 9: each new piece alone is no JSON, and a counted key the person
    already has must not refuse every other edit). A call whose result can't be read counts as a change, and so does
    one that drops a keelokit plugin entry the file enables or a keelokit marketplace it knows (HARN-034); one that only removes what counts is fine."""
    if tool not in ("Write", "Edit", "MultiEdit"):
        return any(turns_hooks_off(x) for x in parts)
    try:
        current = read_data((ROOT / expand_word(path)) if not os.path.isabs(path) else Path(expand_word(path))).decode(
            "utf-8", "replace")
    except OSError:
        current = ""
    after = state_after(tool, args, expand_word(path))
    return after is None or not settings_risks(after) <= settings_risks(current) or \
        bool(keelokit_entries(current, lenient=True) - keelokit_entries(after))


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
    cwd = event.get("cwd")
    HOOK_CWD[0] = cwd if isinstance(cwd, str) and os.path.isabs(cwd) else None  # HARN-052 S3: the session's directory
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


CI_RANGE: list[bool] = []  # [True] in `git-ci` (HARN-050): CI judges a pull request's commits
# HARN-050 (breaker round 2): the paths the merge CI judges now against its first parent holds exactly as a landed
# parent and the base do (main's own change, merged: landed_same's reading in CI); empty for every other listing.
CI_LANDED: set[bytes] = set()
JUDGED: list[Listing] = []  # HARN-050: the listing CI judges now (a commit against one parent), else the staged one


def staged_listing() -> Listing:
    """The listing the rules judge: CI's current one (HARN-050), else the index's (_staged_listing)."""
    return JUDGED[-1] if JUDGED else _staged_listing()


@functools.cache
def _staged_listing() -> Listing:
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


staged_listing.cache_clear = _staged_listing.cache_clear  # what callers that reset the hook's reads call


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


def committed_additions(listing: Listing, contents: dict[str, bytes],
                        at: dict[str, set[int]] | None = None) -> dict[str, list[str] | None]:
    """Each changed file → its added lines: git's own diff of the two blobs by object id (no path, so no attribute,
    textconv or external diff; read as text, HARN-032), every line of a file that is new or changed kind. No rename
    detection: a file moved out of a QA-4 path adds its patterns where it lands (HARN-003). None for a file whose two
    blobs aren't both read and hashed, or whose diff fails (breaker round 1): it can't be judged.
    `contents` holds HEAD's blobs of changed files too. `at`, when given, gets each diffed file's added line numbers.
    """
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
            if at is not None:
                at[path] = {n for hunk in out[start:] if (m := HUNK.match(hunk))
                            for n in range(int(m[1]), int(m[1]) + (1 if m[2] is None else int(m[2])))}
        if any(lines):
            added[path] = lines
    return added


HUNK = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def tamper_completed(path: str, text: str, lines: set[int]) -> str | None:
    """HARN-050 (breaker round 1): a QA-4 pattern of the committed file that one of these added lines completes: a
    non-blank character of the match stands on one (a pattern split over a landed line and an added one, or over two
    commits' lines, that no commit's additions hold whole)."""
    if not lines or path.startswith(".keelokit/") or "/.keelokit/" in path or path.endswith(".md"):  # as tamper_in
        return None
    starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]
    for pattern, label in TAMPER:
        for m in re.finditer(pattern, text):
            if any(not text[i].isspace() and bisect.bisect_right(starts, i) in lines
                   for i in range(m.start(), m.end())):
                return label
    return None


TIP_REF = ["refs/remotes/origin/main"]  # HARN-050: CI names the base commit GitHub merges into instead


@functools.cache
def tip_tree() -> str | None:
    """origin/main's tip tree (in CI, the base commit's), read through its hashed commit object; "" when the ref
    doesn't resolve (nothing has landed), None when it resolves but its commit can't be read so (breaker round 4:
    never "nothing landed" then)."""
    return commit_tree(TIP_REF[0])


@functools.cache
def tip_migrations() -> dict[str, list[tuple[str, tuple[str, str]]]] | None:
    """HARN-050: the tip tree's migration files by case-folded path → [(path, entry)]; None when it can't be read."""
    tip = tip_tree()
    if tip is None:
        return None
    found: dict[str, list[tuple[str, tuple[str, str]]]] = {}
    for raw, entry in (tree_listing(tip) if tip else {}).items():
        path = raw.decode("utf-8", "surrogateescape")
        if "prisma/migrations/" in path.lower():
            found.setdefault(path.lower(), []).append((path, entry))
    return found


def added_over_landed(path: str) -> bool:
    """DB-1 (HARN-050): `path`, added by this commit, is a migration path origin/main has (case-folded, as a
    case-insensitive file system reads it) with another spelling or other content. Unreadable: it counts."""
    if "prisma/migrations/" not in path.lower() or posixpath.basename(path).lower() == "migration_lock.toml":
        return False
    landed = tip_migrations()
    if landed is None:
        return True
    new = staged_listing().new.get(path.encode("utf-8", "surrogateescape"))
    return any(p != path or e != new for p, e in landed.get(path.lower(), []))


def landed_same(path: str, status: str = "M") -> bool:
    """While a merge is in progress: the staged `path` is exactly as a merged parent on origin/main has it, and as
    origin/main's tip has it, so whatever it holds is main's now. How a listing entry maps to the index and the trees
    (the coordinator's rules after breaker rounds 4 and 5, ESC-519 to ESC-521): only a spelling git's NUL-separated
    listing holds, with that status, and only through the ASCII gate (ASCII_PATH); a change needs an index entry under that very spelling
    equal to the landed parent's entry and the tip's; a deletion (`D`) counts only when HEAD has the path and the
    landed parent, the tip and the index lack it. Absence on both sides alone proves nothing; a copy main has since
    changed (a stale landed side commit, an older main commit) is judged whole."""
    if CI_RANGE:  # HARN-050: in CI, the paths of the merge being judged against its first parent that a landed
        return path.encode("utf-8", "surrogateescape") in CI_LANDED  # parent and the base both hold (ci_judge)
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
    problems = judged(listing)
    if shutil.which("gitleaks"):
        if gitleaks(active_allowed(committed_file(REGISTRY))):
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


# HARN-050: names a case-insensitive file system reads as a protected file's are judged as changing it.
PROTECTED = (REGISTRY, CORRECTIONS, STATE)


def symlink_target(listing: Listing, link: bytes) -> tuple[bytes | None, list[bytes]]:
    """HARN-050: the regular file a committed symlink reaches inside the committed tree, resolved as the system does
    (breaker round 1): component by component, a link met anywhere on the way (a directory's too) replaced by its
    target, a `..` taken after it, at most 40 links; and every link met. None for the file when it reaches none
    (outside the tree, a directory, missing, unreadable)."""
    hops: list[bytes] = []
    pending, done = link.split(b"/"), []
    while pending:
        part = pending.pop(0)
        if part in (b"", b"."):
            continue
        if part == b"..":
            if not done:
                return None, hops
            done.pop()
            continue
        here = b"/".join([*done, part])
        entry = listing.new.get(here)
        if entry is None or entry[0] != "120000":
            done.append(part)
            continue
        body = blobs({entry[1]}).get(entry[1])
        if len(hops) >= 40 or body is None or body.startswith(b"/") or b"\0" in body:
            return None, hops
        hops.append(here)
        pending = body.split(b"/") + pending
    final = b"/".join(done)
    entry = listing.new.get(final)
    return (final if entry is not None and entry[0] in ("100644", "100755") else None), hops


def judged(listing: Listing) -> list[str]:
    """The pre-commit's rules on one listing (the index against HEAD, or in CI a commit against one parent): SEC-1,
    SEC-2, QA-4 and DB-1, as `git_pre_commit` reports them."""
    problems = []
    staged_allow = committed_file(REGISTRY)
    allow = active_allowed(staged_allow)
    allow_tamper = False if CI_RANGE else allow_tamper_set()  # CI sees no command line: never the person's yes
    for path, status in listing.items():
        if path not in PROTECTED and path.casefold() in {p.casefold() for p in PROTECTED} and status != "D":
            problems.append(f"QA-4: {shown(path)} is spelled like a protected file ({path.casefold()}): a case-insensitive "
                            "file system reads it as that file")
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
        if status in ("M", "T", "D") and landed_migration(path) or status in ("A", "T") and added_over_landed(path):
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
    added_at: dict[str, set[int]] = {}
    additions = committed_additions(listing, contents, added_at)
    problems += [f"QA-4: {shown(f)} can't be compared with HEAD's copy (an object is missing or doesn't hash to its "
                 "name, or git can't diff them)" for f, lines in additions.items() if lines is None]
    tampered = [(f, lbl) for f, lines in additions.items()
                if lines is not None and (lbl := tamper_in("\n".join(lines), f) or tamper_completed(
                    f, contents[listing.new[f.encode("utf-8", "surrogateescape")][1]].decode("utf-8", "replace"),
                    added_at.get(f, set()))) and not allowed(allow, "QA-4", f)
                and not landed_same(f, listing.get(f, ""))]
    # HARN-050: a symlink makes its target's text run under the link's name (a test file linked to prose, which QA-4
    # doesn't read): a link added or changed (or one on its way) brings its whole target, a changed target its
    # additions, judged as the link's path.
    for raw, entry in listing.new.items():
        if entry[0] != "120000":
            continue
        link = raw.decode("utf-8", "surrogateescape")
        target, hops = symlink_target(listing, raw)
        if target is None or allowed(allow, "QA-4", link):
            continue
        name = target.decode("utf-8", "surrogateescape")
        # the link, or a link on its way (a directory's), added or changed (breaker round 1: a chain retargeted)
        if any(listing.get(h.decode("utf-8", "surrogateescape")) in ("A", "M", "T") for h in hops):
            body = blobs({listing.new[target][1]}).get(listing.new[target][1])
            text = None if body is None else body.decode("utf-8", "replace")
        elif name in additions:
            text = None if additions[name] is None else "\n".join(additions[name])
        else:
            continue
        if text is None:
            problems.append(f"QA-4: {shown(link)} links to {shown(name)}, which can't be read")
        elif lbl := tamper_in(text, link):
            tampered.append((link, lbl))
    if tampered and not allow_tamper:
        problems.append(
            f"QA-4: {shown(tampered[0][0])} adds {tampered[0][1]}. If a human decided this, commit with "
            "`git -c keelokit.allowTamper=true commit …` and say why in the message."
        )
    return problems


# --- HARN-050: CI judges every commit a pull request brings ---------------------------------------------------------
# `guard.py git-ci <base> <head>`: the base is the trunk commit GitHub merges into (landed: DB-1 reads its tree), the
# head the commit CI checked out. Every commit head reaches and base doesn't is judged by `judged`, the pre-commit's
# own rules, against each of its parents; a merge only for its own paths (no parent's clean 3-way result), against
# every parent. Then the whole change, head against its merge base with base. Commits, trees and blobs are read
# through objects that hash to their names; git runs from /usr/bin with no environment variable or config file of
# the job's (only the repository's own config, which the checkout wrote).
CI_MAX_COMMITS = 1000
CI_PATH = "/usr/bin:/bin"
CI_APPEND_ONLY = ("docs/escapes.md",)  # a merge's own resolution keeps every line a landed parent holds (main's)


class CIUnjudgeable(Exception):
    """Something CI must read can't be read so: nothing is judged, the check fails."""


def ci_environment() -> None:
    """The judge's own git calls: git found on CI_PATH only, no GIT_* variable of the job's, no system or global
    config, no replace object, no lazy fetch, no fsmonitor or untracked cache."""
    for key in [k for k in os.environ if k.startswith("GIT_")]:
        del os.environ[key]
    os.environ.update(PATH=CI_PATH, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1",
                      GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    GIT_ENV.clear()
    GIT_ENV.update(os.environ)
    ARGV_PINS[:] = [a for key, value in HOOK_PINS.items() for a in ("-c", f"{key}={value}")]


def ci_commit(oid: str) -> tuple[str, list[str]]:
    """(tree, parents) of the commit `oid`, from its object checked against its name."""
    kind, body = verified([oid]).get(oid, ("", b""))
    header = body.split(b"\n\n", 1)[0].decode("ascii", "replace").split("\n")
    if kind != "commit" or not header[0].startswith("tree ") or not OID.fullmatch(header[0][5:]):
        raise CIUnjudgeable(f"the commit {oid} can't be read as a commit that hashes to its name")
    parents = []
    for line in header[1:]:  # git reads only the run of `parent` lines right after `tree` (ESC-515)
        if not line.startswith("parent "):
            break
        if not OID.fullmatch(line[7:]):
            raise CIUnjudgeable(f"the commit {oid} names a parent git can't read")
        parents.append(line[7:])
    return header[0][5:], parents


_CI_TREES: dict[str, dict[bytes, tuple[str, str]]] = {}


def ci_tree(tree: str) -> dict[bytes, tuple[str, str]]:
    if tree not in _CI_TREES:
        entries = tree_listing(tree) if tree else {}
        if entries is None:
            raise CIUnjudgeable(f"the tree {tree} can't be read whole (an object is missing or doesn't hash to its "
                                "name, one name twice, or a name git never writes)")
        if any(c in (b"", b".", b"..") or c.lower() == b".git" for p in entries for c in p.split(b"/")):
            raise CIUnjudgeable(f"the tree {tree} holds a name git never writes")
        _CI_TREES[tree] = entries
    return _CI_TREES[tree]


def ci_listing(old: dict, new: dict, only: set[bytes] | None = None) -> Listing:
    listing = Listing()
    listing.head, listing.new = old, new
    for raw in sorted((old.keys() | new.keys()) if only is None else only):
        before, after = old.get(raw), new.get(raw)
        if before == after:
            continue
        listing[raw.decode("utf-8", "surrogateescape")] = "A" if before is None else "D" if after is None else \
            "T" if kind_of(before[0]) != kind_of(after[0]) else "M"
    return listing


def ci_merge_base(*commits: str) -> str | None:
    """The single merge base of the commits, or None (none, or several: no clean 3-way result to read)."""
    out = plain_git("merge-base", "--all", *commits)
    bases = out.stdout.decode("ascii", "replace").split()
    return bases[0] if out.returncode == 0 and len(bases) == 1 and OID.fullmatch(bases[0]) else None


def ci_own_paths(tree: dict, parents: list[dict], base: dict | None) -> set[bytes]:
    """A merge's own paths: those whose entry is no parent's clean per-path 3-way result. With no single merge base
    (or more than two parents) every path some parent differs on is its own."""
    paths = set(tree).union(*parents)
    own = set()
    for raw in paths:
        mine, sides = tree.get(raw), [p.get(raw) for p in parents]
        if all(s == mine for s in sides):
            continue
        if base is None or len(parents) != 2:
            own.add(raw)
            continue
        b, (one, two) = base.get(raw), sides
        clean = one if one == two else two if one == b else one if two == b else "conflict"
        if clean == "conflict" or clean != mine:
            own.add(raw)
    return own


def ci_append_only(listing: Listing, merge_base: dict | None) -> list[str]:
    """CI_APPEND_ONLY: each line the parent's file holds that the merge base's doesn't (main's new lines) is still in
    the merge's; with no single merge base, each line it holds. A line both sides had may be edited by the other side
    (breaker round 1: an escape's citation or number fixed on the branch while main appended a row made GitHub's own
    merge fail)."""
    problems = []
    for path in CI_APPEND_ONLY:
        if path not in listing:
            continue
        raw = path.encode()
        old, new = listing.head.get(raw), listing.new.get(raw)
        common = merge_base.get(raw) if merge_base is not None else None
        bodies = blobs({e[1] for e in (old, new, common) if e})
        before = bodies.get(old[1]) if old else b""
        after = bodies.get(new[1]) if new else b""
        known = bodies.get(common[1]) if common else b""
        if before is None or after is None or known is None:
            problems.append(f"QA-4: {path} can't be read as the merge, its parent and their merge base hold it")
            continue
        kept, known = set(after.split(b"\n")), set(known.split(b"\n")) if merge_base is not None else set()
        if any(line not in kept for line in before.split(b"\n") if line.strip() and line not in known):
            problems.append(f"QA-4: the merge's own resolution of {path} drops lines main holds (it is append-only)")
    return problems


def ci_strict(raw: bytes) -> bool:
    """HARN-050 (breaker round 4): a path a merge of a landed commit is excused for only as the base holds it: a
    migration (DB-1, in any case, as added_over_landed reads it; not migration_lock.toml) or an .env file (SEC-2)."""
    path = raw.decode("utf-8", "surrogateescape")
    return ("prisma/migrations/" in path.lower() and posixpath.basename(path).lower() != "migration_lock.toml"
            or is_env_file(path))


def ci_no_wider(raw: bytes, new: dict, tip: dict) -> bool:
    """HARN-050 (breaker round 2): whether the merge's copy of `raw` grants nothing the base's doesn't, when `raw` is
    the registry (its active entries, all the base's) or state.toml (no delegating approval table but the base's);
    always for any other path. An unreadable copy grants everything."""
    if raw not in (REGISTRY.encode(), STATE.encode()) or new.get(raw) == tip.get(raw):
        return True
    entries = [e for e in (new.get(raw), tip.get(raw)) if e]
    if any(e[0] not in ("100644", "100755") for e in entries):
        return False
    bodies = blobs({e[1] for e in entries})
    if any(e[1] not in bodies or len(bodies[e[1]]) > MAX_DATA for e in entries):
        return False
    mine, theirs = (bodies[e[1]] if e else None for e in (new.get(raw), tip.get(raw)))
    if raw == REGISTRY.encode():
        landed = active_allowed(theirs)
        return all(e in landed for e in active_allowed(mine))
    return not delegates(approval_of(mine)) or approval_of(mine) == approval_of(theirs)


def git_ci(base: str, head: str) -> int:
    """`guard.py git-ci <base> <head>` (HARN-050): 0 when every commit head brings passes the pre-commit's rules, 1
    when one doesn't, 2 when CI can't judge them."""
    CI_RANGE.append(True)
    ci_environment()
    try:
        failures = ci_judge(base, head)
    except CIUnjudgeable as e:
        print(f"✖ the commits can't be judged: {e}", file=sys.stderr)
        return 2
    for where, problem in failures:
        print(f"✖ {where}: {problem}", file=sys.stderr)
    if failures:
        rules = sorted({m.group(0) for _, p in failures if (m := re.match(r"[A-Z]+-[0-9]+", p))})
        print(f"  Failed: {', '.join(rules)}. CI judges each commit with the pre-commit's rules and can't see the "
              "person's yes (keelokit.allowTamper on a commit's command line): only the person can merge past this "
              "check (HARN-050).", file=sys.stderr)
        return 1
    print("The commits judged pass the pre-commit's rules.")
    return 0


def ci_judge(base: str, head: str) -> list[tuple[str, str]]:
    if not OID.fullmatch(base) or not OID.fullmatch(head):
        raise CIUnjudgeable("git-ci takes the base and the head as full object names")
    for name in (base, head):
        ci_commit(name)
    if (problem := replaced()):
        raise CIUnjudgeable(problem)
    TIP_REF[0] = base
    if tip_tree() is None or tip_migrations() is None:
        raise CIUnjudgeable(f"the base {base} can't be read whole")
    ci_tree(tip_tree())
    out = plain_git("rev-list", "--topo-order", "--reverse", head, "--not", base)
    commits = out.stdout.decode("ascii", "replace").split()
    if out.returncode != 0 or not all(OID.fullmatch(c) for c in commits):
        raise CIUnjudgeable(f"git can't list the commits {head} brings over {base}")
    if len(commits) > CI_MAX_COMMITS:
        raise CIUnjudgeable(f"{len(commits)} commits, over the {CI_MAX_COMMITS} the judge reads")
    failures: list[tuple[str, str]] = []

    def judge(where: str, listing: Listing) -> None:
        JUDGED[:] = [listing]
        try:
            found = judged(listing)
        finally:
            JUDGED.clear()
        failures.extend((where, p) for p in found)

    shallow = plain_git("rev-parse", "--is-shallow-repository").stdout.strip()
    if shallow != b"false":
        raise CIUnjudgeable("the clone is shallow (or git can't say): the commits' parents can't all be read")
    for commit in commits:
        tree, parents = ci_commit(commit)
        new = ci_tree(tree)
        sides = [ci_tree(ci_commit(p)[0]) for p in parents]
        short = commit[:12]
        if len(parents) <= 1:
            judge(f"commit {short}", ci_listing(sides[0] if sides else {}, new))
            continue
        if len(parents) > 2:
            failures.append((f"merge {short}", f"HARN-050: an octopus merge ({len(parents)} parents): CI judges "
                                               "merges of two parents only; make it a chain of two-parent merges"))
        mb = ci_merge_base(*parents) if len(parents) == 2 else None
        common = ci_tree(ci_commit(mb)[0]) if mb else None
        own = ci_own_paths(new, sides, common)
        landed = []
        for parent in parents:
            on_base = plain_git("merge-base", "--is-ancestor", parent, base).returncode
            if on_base not in (0, 1):
                raise CIUnjudgeable(f"git can't say whether {parent} is on the base")
            landed.append(on_base == 0)
        # The pre-commit's own view of the merge (breaker rounds 1 and 2): against the first parent, every path the
        # merge changes, in the merge's context (its registry, the links and targets beside it). A path exactly as a
        # parent on the base holds it (main's own change, merged) is excused its own problems, as landed_same excuses
        # them, but stays in the listing: a link beside it is judged with main's lines of its target. The registry and
        # the approval table are excused only when they let through nothing the base's don't (an old main commit
        # merged can't bring back an entry the person revoked). A path the merge resolved itself (its own: no clean
        # 3-way result gives it) is excused only when the base holds it so too, as landed_same asks (breaker round 3:
        # a hand resolution, or a parent the branch already has, set a path back to an old landed copy, dropping a
        # landed migration or the person's correction rows, and a later commit put it back). A migration or an .env
        # file is excused only so, clean or not (breaker round 4: a branch forked from a landed story commit that still
        # had a migration merged the next one, which had dropped it, and git's own clean merge dropped main's landed
        # migration). Main never changes a landed migration nor holds an .env file its registry doesn't let through, so
        # a merge of main's own changes loses nothing to this.
        tip = ci_tree(tip_tree())
        landed_now = {raw for raw in sides[0].keys() | new.keys() if sides[0].get(raw) != new.get(raw)
                      and any(on and side.get(raw) == new.get(raw) for on, side in zip(landed[1:], sides[1:]))
                      and (raw not in own and not ci_strict(raw) or tip.get(raw) == new.get(raw))
                      and ci_no_wider(raw, new, tip)}
        for i, (parent, side) in enumerate(zip(parents, sides)):
            where = f"merge {short} against its parent {parent[:12]}"
            CI_LANDED.update(landed_now if i == 0 else ())
            try:
                judge(where, ci_listing(side, new, None if i == 0 else own))
            finally:
                CI_LANDED.clear()
            if landed[i]:
                failures.extend((where, p) for p in ci_append_only(ci_listing(side, new, own), common))
    # The whole change as it lands: what no single commit shows (a pattern split over two commits' lines).
    mb = ci_merge_base(base, head)
    if mb is None:
        raise CIUnjudgeable(f"{head} and {base} have no single merge base")
    judge(f"the whole change ({mb[:12]}..{head[:12]})", ci_listing(ci_tree(ci_commit(mb)[0]), ci_tree(ci_commit(head)[0])))
    return failures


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
    if mode == "git-ci":
        if len(argv) != 3:
            print("Keelokit guard: git-ci <base> <head> (full object names)", file=sys.stderr)
            return 2
        return git_ci(argv[1], argv[2])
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
