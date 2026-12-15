#!/usr/bin/env python3
"""Print the test modules of one CI shard: `python3 scripts/unit_shard.py <shard> <shards>` (1-based).

The unit suite outgrew one 10-minute CI job (it reached 9m54s on 2026-11-23). Keelokit's rule is to split a
slow job, never to raise its timeout, so CI runs the suite in shards. Each tests/test_*.py goes to exactly one
shard, the slowest first onto the lightest shard, so the split is deterministic and every new test file lands
somewhere without editing the workflow.

How slow a file is comes from SECONDS, measured (each module alone, `python3 -m unittest <module>`); file size did
not track it (LEDGER-010: test_verify_operativo is mid-sized and the slowest, and the size split left one of three
shards at twice the others). A file the table lacks weighs its size, scaled to seconds by the files it has.
Re-measure when a shard nears the job's timeout."""
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1] / "tests"
# The test files: verify.sh discovers by it and a mutation run's tests/ may hold nothing else (tests/test_scripts.py).
PATTERN = "test_*.py"


# Seconds per module, measured 2026-11-24 on a 4-core machine, two modules at a time (test_breaker and
# test_ledger_swarm re-measured 2026-11-28 for HARN-022, after its breaker rounds; test_breaker again after round 17;
# test_guard, test_guard_corrections and test_breaker re-measured 2026-11-30 for HARN-032, after HARN-027 landed;
# test_mutation 2026-11-30 for HARN-001: 455 s with test_guard_mutants on a loaded machine, each toy run building mutmut
# afresh since ESC-501's --no-cache; then split in three, test_mutation_refusals and test_mutation_isolation, after its
# 460 s in CI ran shard 1 into the timeout, and each re-measured two at a time; test_guard and test_guard_corrections
# again 2026-12-01 for HARN-034, whose tests moved from test_guard to test_guard_settings, with test_doctor, test_hooks
# and test_first_commit, after a shard holding them ran 9m50s on CI, test_guard_settings again after its rounds 20 to 29
# (110 s where test_ledger took 218 s); test_breaker re-measured 2026-12-01 for HARN-025,
# after its breaker round 27: 451 s alone on a machine where test_ledger took 279 s, so 396 s at this table's speed,
# then split in three along its classes, test_breaker_rounds and test_breaker_stories, each measured alone the same
# way: 75 s, 206 s and 169 s where test_ledger took 280 s; test_doctor_lint and test_doctor_lint_presets 2026-12-01 for
# HARN-033, each alone with an empty npm cache as CI has it, plus a tenth: together, about 305 s in CI ran its shard
# into the timeout before they were split; test_guard_commit_tree 2026-12-01 for HARN-036,
# alone, after its breaker rounds; test_doctor_switches 2026-12-01 for HARN-029: 73 s alone after its breaker rounds,
# rounded up for CI; for HARN-042 on 2026-12-06, after the PLAN stories and the last breaker rounds of HARN-002,
# HARN-027 and LEDGER-014, each alone, two at a time, where test_ledger took 266 s and 274 s, scaled to this table's
# 245 s and rounded up: test_doctor, test_breaker, test_ledger_swarm, test_dashboard (in Chromium, as CI runs it) and
# test_doctor_lint (an empty npm cache), the files the table lacked, and test_doctor_prd (593 s alone) and
# test_doctor_quality (401 s) after each was split along its tests into a _more file, each half measured the same way;
# then test_guard, 410 s alone where test_ledger took 281 s (about 358 s here) after HARN-034's rounds, split along its
# classes into test_guard_trusted, both halves measured the same way where test_ledger took 270 s and 279 s);
# test_guard_continuations 2026-12-05 for HARN-039, 24 s alone after its round 4; test_guard_expansions 2026-12-05 for
# HARN-040, 30 s alone after its round 4; test_guard_location 2026-12-06 for HARN-041, 83 s alone after its round 9;
# test_guard_comments 2026-12-08 for HARN-046, 98 s alone after its round 4; test_guard_hidden_lines 2026-12-08 for
# HARN-047, 53 s alone after its round 5; test_guard_split 2026-12-10 for HARN-048, 76 s alone after its round 6;
# test_guard_redirections 2026-12-11 for HARN-049, 105 s alone after its round 3; rounded up for CI; then after its
# round 6 at what CI took, 167 s, where alone two at a time it scaled to 100 s: its bash oracle runs slower on CI's
# runner, and at 110 its shard's tests took 371 s in CI); test_guard_ci_range 2026-12-12 for HARN-050, 22 s alone,
# rounded up for CI; test_guard_everyday 2026-12-12 for HARN-051, 27 s alone, rounded up for CI (its data module
# test_guard_corpora holds no tests); test_guard_config_programs 2026-12-14 for HARN-052, 28 s alone, rounded up (its fourteen shards then went to fifteen).
SECONDS = {
    "test_verify_operativo": 254, "test_ledger": 245, "test_ledger_harbor": 40, "test_ledger_swarm": 97, "test_breaker": 88, "test_breaker_rounds": 180, "test_breaker_stories": 148, "test_doctor": 233, "test_run_local": 105, "test_guard": 259, "test_guard_settings": 124,
    "test_verify": 80, "test_dashboard": 106, "test_hooks": 48, "test_guard_corrections": 33, "test_guard_mutants": 2, "test_copier": 13,
    "test_ux_gate": 10, "test_first_commit": 12, "test_landing": 6, "test_verify_plan": 3, "test_process": 3,
    "test_scripts": 2, "test_session_titles": 1, "test_release": 1, "test_ci": 1, "test_workflows": 0.5,
    "test_paths": 0.5, "test_mutation": 124, "test_mutation_refusals": 209, "test_mutation_isolation": 222,
    "test_doctor_lint": 206, "test_doctor_lint_presets": 165, "test_guard_commit_tree": 30, "test_doctor_switches": 85,
    "test_doctor_prd": 272, "test_doctor_prd_more": 290, "test_doctor_quality": 198, "test_doctor_quality_more": 194,
    "test_doctor_story_shape": 42, "test_dashboard_coverage": 23, "test_template_update": 13, "test_feature_intake": 3,
    "test_planning_audits": 0.5, "test_guard_trusted": 92,
    "test_guard_continuations": 25, "test_guard_expansions": 35, "test_guard_location": 85,
    "test_guard_comments": 100, "test_guard_hidden_lines": 55, "test_guard_split": 80,
    "test_guard_redirections": 170,
    "test_guard_ci_range": 45, "test_guard_everyday": 40, "test_guard_corpora": 0.5,
    "test_guard_config_programs": 30,
}


def weights(files: list[Path]) -> dict[str, float]:
    """module -> its weight in seconds: SECONDS, else its size at the seconds per byte of the measured files."""
    known = [f for f in files if f.stem in SECONDS]
    size = sum(f.stat().st_size for f in known)
    rate = sum(SECONDS[f.stem] for f in known) / size if size else 1.0
    return {f.stem: SECONDS.get(f.stem, f.stat().st_size * rate) for f in files}


def shards(k: int) -> list[list[str]]:
    files = list(TESTS.glob(PATTERN))
    weight = weights(files)
    bins: list[list[str]] = [[] for _ in range(k)]
    load = [0.0] * k
    for name in sorted(weight, key=lambda n: (-weight[n], n)):
        i = load.index(min(load))
        bins[i].append(name)
        load[i] += weight[name]
    return [sorted(b) for b in bins]


def main(argv: list[str]) -> int:
    try:
        n, k = int(argv[0]), int(argv[1])
        if not 1 <= n <= k:
            raise ValueError
    except (IndexError, ValueError):
        print("usage: unit_shard.py <shard> <shards>, 1 <= shard <= shards", file=sys.stderr)
        return 2
    print(" ".join(shards(k)[n - 1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
