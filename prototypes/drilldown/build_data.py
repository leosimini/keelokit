#!/usr/bin/env python3
"""Build data.json for the drill-down prototype from a Keelokit project's real files and git.

    python3 prototypes/drilldown/build_data.py [--root DIR] [--out FILE] [--no-show] [--inline FILE [--page PAGE]]

Reads, never writes the project: .keelokit/state.toml, .keelokit/answers.yml, docs/context/*.md,
docs/prd.md (the PLAN format when present: SC-, JRN-, MET-, NFR- ids), backlog/epics.md,
backlog/stories/*.md, docs/escapes.md, docs/bugbash/*/report.md, `ledger.py --json`,
`ledger.py show <ID> --json` (skipped with --no-show), `git worktree list` and the origin branches.
Prototype only (docs/dashboard-drilldown.md): the plugin's dashboard.py is the real generator.
Stdlib only (Python 3.11+ for tomllib).
"""
import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAGES = [
    ("intake", "Intake", "docs/context/"),
    ("prd", "PRD", "docs/prd.md"),
    ("stack", "Stack", "docs/stack.md"),
    ("backlog", "Backlog", "backlog/"),
    ("build", "Build", "ledger"),
    ("ship", "Ship", "CHANGELOG.md, tags"),
]
ROUND_RE = re.compile(r"^- Round (\d+) · head ([0-9a-f]{7,40}) · (.+)$")
SEV_RE = re.compile(r"\b(HIGH|MEDIUM–HIGH|MEDIUM|LOW–MEDIUM|LOW)\b")
ESC_RE = re.compile(r"ESC-\d+")
SCEN_RE = re.compile(r"Scenario(?: Outline)?: \[(S\d+)\]\s*(.*)")


def run(root: Path, *cmd: str, ok=(0,)) -> str:
    res = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    if res.returncode not in ok:
        raise SystemExit(f"{' '.join(cmd)} exited {res.returncode}: {res.stderr.strip()[:300]}")
    return res.stdout


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def sections(text: str, level: str = "## ") -> dict[str, str]:
    out, name, buf = {}, None, []
    for line in text.splitlines():
        if line.startswith(level):
            if name is not None:
                out[name] = "\n".join(buf).strip()
            name, buf = line[len(level):].strip(), []
        elif name is not None:
            buf.append(line)
    if name is not None:
        out[name] = "\n".join(buf).strip()
    return out


def table(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        if line.startswith("|") and not re.match(r"^\|[\s\-|:]+\|$", line):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows[1:] if rows else []


# ------------------------------------------------------------------------------------------ context

def context(root: Path) -> dict:
    files = []
    for f in sorted((root / "docs/context").glob("*.md")):
        text = read(f)
        title = next((ln[2:] for ln in text.splitlines() if ln.startswith("# ")), f.stem)
        files.append({"path": str(f.relative_to(root)), "title": title,
                      "sections": list(sections(text)), "lines": text.count("\n")})
    gaps = [{"id": r[0], "file": r[1], "missing": r[2], "owner": r[3], "question": r[4],
             "blocking": r[5] if len(r) > 5 else ""}
            for r in table(read(root / "docs/context/gaps.md")) if r and r[0].startswith("GAP-")]
    invs = []
    for m in re.finditer(r"(?m)^- \[(INV-\d+)\]\s*(?:\[(\w+)\])?\s*(.*?)(?:\s+—\s+class:\s*(.*))?$",
                         read(root / "docs/context/domain.md")):
        invs.append({"id": m[1], "level": m[2] or "", "text": m[3], "class": m[4] or ""})
    return {"files": files, "gaps": gaps, "invariants": invs}


# ---------------------------------------------------------------------------------------------- prd

def prd(root: Path) -> dict:
    """docs/prd.md in the PLAN format when it exists; otherwise product.md's tables, without ids."""
    text = read(root / "docs/prd.md")
    if text:
        ids = lambda p: [{"id": m[1], "text": m[2].strip()} for m in re.finditer(rf"(?m)^.*?\b({p}-\d+)\b\W*(.*)$", text)]
        return {"source": "docs/prd.md", "has_ids": True, "scope": ids("SC"), "journeys": ids("JRN"),
                "metrics": ids("MET"), "nfrs": ids("NFR"), "out": []}
    prod = sections(read(root / "docs/context/product.md"))
    metrics = [{"id": None, "text": r[0], "target": r[1], "by": r[2]} for r in table(prod.get("Success metrics", ""))]
    out = [{"id": None, "text": ln[2:].strip(), "bucket": "Out"}
           for ln in prod.get("Out of scope for launch", "").splitlines() if ln.startswith("- ")]
    users = [{"id": None, "text": ln[2:].strip()} for ln in prod.get("Users", "").splitlines() if ln.startswith("- ")]
    return {"source": "docs/context/product.md", "has_ids": False, "scope": out, "journeys": users,
            "metrics": metrics, "nfrs": [], "problem": prod.get("Problem", "")}


# ------------------------------------------------------------------------------------------ backlog

def epics(root: Path) -> list[dict]:
    text = read(root / "backlog/epics.md")
    head = text.split("\n## ", 1)[0]
    out = []
    for r in table(head):
        if len(r) >= 2 and re.fullmatch(r"[A-Z]+", r[0]):
            out.append({"id": r[0], "goal": r[1], "serves": r[2] if len(r) > 2 else "",
                        "outside": r[3] if len(r) > 3 else ""})
    return out


def short(text: str, cap: int = 420) -> str:
    """The text up to the last full sentence that fits in cap characters."""
    text = " ".join(text.split())
    if len(text) <= cap:
        return text
    cut = text[:cap]
    end = max(cut.rfind(". "), cut.rfind("; "))
    return (cut[:end + 1] if end > cap // 3 else cut.rsplit(" ", 1)[0]) + " …"


def story_file(path: Path) -> dict:
    text = read(path)
    if not text.startswith("+++"):
        return {}
    _, fm, body = text.split("+++", 2)
    meta = tomllib.loads(fm)
    sec = sections(body)
    scen = [{"id": m[1], "title": m[2].strip()} for m in SCEN_RE.finditer(sec.get("Acceptance criteria", ""))]
    units = [{"unit": r[0], "type": r[1] if len(r) > 1 else "", "file": r[2] if len(r) > 2 else ""}
             for r in table(sec.get("Testable units", ""))]
    rounds = []
    for ln in sec.get("Breaker rounds", "").splitlines():
        m = ROUND_RE.match(ln)
        if m:
            tail = m[3]
            n = re.match(r"(\d+) findings?", tail)
            rounds.append({"n": int(m[1]), "head": m[2][:12], "clean": tail.startswith("clean"),
                           "findings": int(n[1]) if n else (0 if tail.startswith("clean") else None),
                           "severities": sorted(set(SEV_RE.findall(tail.split("·")[0]))),
                           "escapes": ESC_RE.findall(tail), "summary": tail})
    addenda = [k for k in sec if k.startswith("Addendum") or k.startswith("Result")]
    context_txt = sec.get("Context", "")
    dont = re.search(r"(?s)Does NOT do:?\s*(.*)", context_txt)
    return {**meta, "context": context_txt.split("\n\n")[0][:600], "does_not": (short(dont[1].split("\n\n")[0]) if dont else ""),
            "user_story": sec.get("User story", "")[:500], "scenarios": scen, "units": units,
            "dod": sec.get("Definition of done", "")[:500], "rounds": rounds, "addenda": addenda}


def test_refs(root: Path) -> dict[str, list[str]]:
    """'<ID>.S<n>' (or HARN_034_S1) cited in a test title → the test files that cite it."""
    out: dict[str, set[str]] = {}
    for f in (root / "tests").rglob("test_*.py"):
        for m in re.finditer(r"(?<![A-Za-z])([A-Z]{2,})[-_](\d{3})[._](S\d+)(?!\d)", read(f)):
            out.setdefault(f"{m[1]}-{m[2]}.{m[3]}", set()).add(str(f.relative_to(root)))
    return {k: sorted(v) for k, v in out.items()}


def role_of(subject: str) -> str:
    """Which role a commit's subject suggests. Inferred: no commit records it (see the design doc)."""
    s = subject.lower()
    if "cold breaker" in s or "breaker round" in s or re.search(r"\bround \d+", s):
        return "breaker"
    if s.startswith("test(") or "failing test" in s or "acceptance test" in s:
        return "verifier"
    if "review" in s:
        return "reviewer"
    if s.startswith("docs(") or s.startswith("chore("):
        return "coordinator"
    return "builder"


def sessions_of(commits: list[dict]) -> list[dict]:
    by: dict[str, dict] = {}
    for c in commits:
        key = c.get("session") or "(sin sesión)"
        s = by.setdefault(key, {"session": c.get("session"), "commits": 0, "first": c["date"], "last": c["date"],
                                "roles": {}})
        s["commits"] += 1
        s["first"], s["last"] = min(s["first"], c["date"]), max(s["last"], c["date"])
        r = role_of(c["subject"])
        s["roles"][r] = s["roles"].get(r, 0) + 1
    return sorted(by.values(), key=lambda s: s["first"])


# --------------------------------------------------------------------------------------------- live

def live(root: Path, trunk: str) -> dict:
    wts, cur = [], {}
    for ln in run(root, "git", "worktree", "list", "--porcelain").splitlines() + [""]:
        if not ln:
            if cur:
                wts.append(cur)
            cur = {}
        else:
            k, _, v = ln.partition(" ")
            cur[k] = v or True
    worktrees = [{"path": w.get("worktree"), "branch": str(w.get("branch", "")).removeprefix("refs/heads/"),
                  "head": str(w.get("HEAD", ""))[:12]} for w in wts]
    for w in worktrees:
        cfg = subprocess.run(["git", "-C", w["path"], "config", "--worktree", "keelokit.story"],
                             capture_output=True, text=True)
        w["story"] = cfg.stdout.strip() or None
    branches = []
    fmt = "%(refname:short)|%(committerdate:iso-strict)|%(objectname:short)"
    for ln in run(root, "git", "for-each-ref", f"--format={fmt}", "refs/remotes/origin").splitlines():
        name, date, sha = ln.split("|")
        if name in ("origin", f"origin/{trunk}", "origin/HEAD", "origin/release"):
            continue
        ahead = run(root, "git", "rev-list", "--count", f"origin/{trunk}..{name}").strip()
        if ahead != "0":
            parts = set(re.findall(r"(?m)^(?:Part-of|Story): ([A-Z]+-\d+)$",
                                   run(root, "git", "log", "--format=%B", f"origin/{trunk}..{name}")))
            branches.append({"branch": name.removeprefix("origin/"), "date": date, "head": sha,
                             "ahead": int(ahead), "stories": sorted(parts)})
    branches.sort(key=lambda b: b["date"], reverse=True)
    return {"worktrees": worktrees, "branches": branches[:25], "branches_total": len(branches)}


# ------------------------------------------------------------------------------------------ escapes

def escapes(root: Path) -> dict:
    rows = [r for r in table(read(root / "docs/escapes.md")) if r and r[0].startswith("ESC-")]
    by_month: dict[str, int] = {}
    for r in rows:
        by_month[r[1][:7]] = by_month.get(r[1][:7], 0) + 1
    return {"total": len(rows), "by_month": by_month,
            "rows": {r[0]: {"date": r[1], "found_by": r[2], "what": r[3][:400], "class": r[4] if len(r) > 4 else "",
                            "check": r[5][:300] if len(r) > 5 else ""} for r in rows}}


def bugbashes(root: Path) -> list[dict]:
    out = []
    for rep in sorted((root / "docs/bugbash").glob("*/report.md")):
        sec = sections(read(rep))
        f = [{"id": r[0], "lens": r[1], "sev": r[2], "title": r[3], "status": r[4]}
             for r in table(sec.get("Findings", "")) if len(r) >= 5]
        out.append({"date": rep.parent.name, "path": str(rep.relative_to(root)), "findings": f,
                    "pending": [{"id": m[1], "text": m[2][:240]} for m in
                                re.finditer(r"(?m)^- \*\*([A-Z0-9-]+)\*\* — (.*)$", sec.get("Pending decisions", ""))]})
    return out


# --------------------------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(HERE.parents[1]))
    ap.add_argument("--out", default=str(HERE / "data.json"))
    ap.add_argument("--no-show", action="store_true")
    ap.add_argument("--inline", metavar="FILE", help="also write the page with the data embedded (works from file://)")
    ap.add_argument("--page", default=str(HERE / "index.html"), help="the page --inline embeds into (v2: v2/index.html, with its demo.json)")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    state = tomllib.loads(read(root / ".keelokit/state.toml"))
    ans = dict(re.findall(r"(?m)^(\w+): (.*)$", read(root / ".keelokit/answers.yml")))
    ledger_py = root / ".keelokit/bin/ledger.py"
    led = json.loads(run(root, sys.executable, str(ledger_py), "--json", ok=(0, 1)))
    trunk = led.get("trunk", "main")
    tests = test_refs(root)
    esc = escapes(root)

    stories = []
    for path in sorted((root / "backlog/stories").glob("*.md")):
        sf = story_file(path)
        if not sf:
            continue
        rec = next((s for s in led["stories"] if s["id"] == sf["id"]), {})
        why = {}
        if not a.no_show:
            shown = json.loads(run(root, sys.executable, str(ledger_py), "show", sf["id"], "--json", ok=(0, 1)))
            why = shown.get("why") or {}
        commits = [{"sha": c["sha"][:12], "date": c["date"], "kind": c["kind"], "subject": c["subject"],
                    "session": c.get("session"), "role": role_of(c["subject"]), "body": " ".join(c.get("body") or [])[:400]}
                   for c in why.get("commits", [])]
        esc_ids = sorted({ESC_RE.search(line)[0] for line in why.get("escapes", []) if ESC_RE.search(line)},
                         key=lambda e: int(e[4:]))
        for sc in sf["scenarios"]:
            sc["tests"] = tests.get(f"{sf['id']}.{sc['id']}", [])
        stories.append({
            "id": sf["id"], "epic": sf.get("epic"), "title": sf.get("title"), "wave": sf.get("wave"),
            "depends_on": sf.get("depends_on", []), "touches": sf.get("touches", []),
            "dimensions": sf.get("dimensions", []), "invariants": sf.get("invariants", []),
            "serves": sf.get("serves", []), "nfrs": sf.get("nfrs", []), "origin": sf.get("origin"),
            "context": sf["context"], "does_not": sf["does_not"], "user_story": sf["user_story"],
            "scenarios": sf["scenarios"], "units": sf["units"], "dod": sf["dod"], "addenda": sf["addenda"],
            "rounds": sf["rounds"], "path": str(path.relative_to(root)),
            "state": rec.get("state", "unknown"), "since": rec.get("since"), "since_exact": rec.get("since_exact"),
            "version": rec.get("version"), "commit": (rec.get("commit") or "")[:12] or None,
            "reconstructed": rec.get("reconstructed"), "attempts": rec.get("attempts", []),
            "branches": rec.get("branches", []), "workers": rec.get("workers", []),
            "delivered": rec.get("delivered"), "swarm": rec.get("swarm", []),
            "commits": commits, "sessions": sessions_of(commits), "escapes": esc_ids,
            "findings": why.get("findings", []), "convoy_events": why.get("convoy_events", []),
        })

    ep = epics(root)
    for e in ep:
        mine = [s for s in stories if s["epic"] == e["id"]]
        e["stories"] = [s["id"] for s in mine]
        e["done"] = sum(s["state"] in ("on-trunk", "in-version", "in-staging", "in-production") for s in mine)

    gates = state.get("gates", {})
    has_prd = (root / "docs/prd.md").exists()
    has_stack = (root / "docs/stack.md").exists()
    done_n = sum(s["state"] in ("on-trunk", "in-version") for s in stories)
    versions = sorted({s["version"] for s in stories if s["version"]}, key=lambda v: [int(x) for x in v[1:].split(".")])
    stage_status = {
        "intake": ("done", gates.get("intake")),
        "prd": ("skipped" if ans.get("mode") == "harness" and not has_prd else ("done" if gates.get("product") else "todo"), gates.get("product")),
        "stack": ("skipped" if ans.get("mode") == "harness" and not has_stack else ("done" if gates.get("stack") else "todo"), gates.get("stack")),
        "backlog": ("done" if gates.get("backlog") else "todo", gates.get("backlog")),
        "build": ("active" if done_n < len(stories) else "done", None),
        "ship": ("active" if versions else "todo", None),
    }
    data = {
        "schema": "drilldown-proto/1",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "project": {"name": ans.get("project_name", root.name), "mode": ans.get("mode"),
                    "description": ans.get("description"), "lang": state.get("dashboard", {}).get("lang", "en"),
                    "trunk": trunk, "trunk_sha": (led.get("trunk_sha") or "")[:12], "history": led.get("history"),
                    "run": state.get("run", {}), "gates": gates,
                    "plugin_version": json.loads(read(root / ".claude-plugin/plugin.json") or "{}").get("version")},
        "stages": [{"id": i, "name": n, "source": src, "status": stage_status[i][0], "date": stage_status[i][1]}
                   for i, n, src in STAGES],
        "context": context(root), "prd": prd(root), "epics": ep, "stories": stories,
        "versions": versions, "escapes": esc, "bugbashes": bugbashes(root),
        "ledger": {"unattributed": len(led.get("unattributed", [])), "diffs": led.get("diffs", []),
                   "harbor": led.get("harbor"), "swarm": led.get("swarm"), "risky_open": led.get("risky_open")},
        "live": live(root, trunk),
    }
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if a.inline:
        page_path = Path(a.page)
        page = read(page_path)
        for name, value in (("keelokit-data", data), ("keelokit-demo", None)):
            if value is None:
                demo = page_path.parent / "demo.json"
                if not demo.exists():
                    continue
                value = json.loads(read(demo))
            blob = json.dumps(value, ensure_ascii=False).replace("</", "<\\/")
            marker = f'<script id="{name}" type="application/json">null</script>'
            page = page.replace(marker, marker.replace("null", blob))
        Path(a.inline).write_text(page, encoding="utf-8")
    print(f"{a.out}: {len(stories)} stories, {len(ep)} epics, {esc['total']} escapes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
