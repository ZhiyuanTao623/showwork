"""Deterministic generator for the synthetic retrieval example.

No trained models are involved: outcomes are written from fixed counts.
"""

from __future__ import annotations

import csv
import io

HEADER = ["query_id", "group", "model_a_hit", "model_b_hit"]

# (both hit, A only, B only, neither) per group
COUNTS = {
    "common": (70, 11, 2, 7),
    "rare": (1, 1, 7, 1),
}


def rows() -> list[list[str]]:
    out: list[list[str]] = []
    n = 0
    for group, (both, a_only, b_only, neither) in COUNTS.items():
        for a, b, count in ((1, 1, both), (1, 0, a_only), (0, 1, b_only), (0, 0, neither)):
            for _ in range(count):
                n += 1
                out.append([f"q{n:03d}", group, str(a), str(b)])
    return out


def outcomes_csv() -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows())
    return buffer.getvalue().encode()


ANALYSIS_SCRIPT = '''"""Recall@1 for the synthetic retrieval example (standard library only).

Usage: python analyze.py outcomes.csv
"""

import csv
import sys
from collections import defaultdict


def main(path):
    hits = defaultdict(lambda: {"a": 0, "b": 0, "n": 0})
    with open(path, newline="") as handle:
        for row in csv.DictReader(handle):
            group = hits[row["group"]]
            group["a"] += int(row["model_a_hit"])
            group["b"] += int(row["model_b_hit"])
            group["n"] += 1
    total = sum(g["n"] for g in hits.values())
    for model in ("a", "b"):
        per_query = sum(g[model] for g in hits.values()) / total
        equal_groups = sum(g[model] / g["n"] for g in hits.values()) / len(hits)
        print(f"Model {model.upper()}: per-query Recall@1 = {per_query:.0%}, equal-group Recall@1 = {equal_groups:.0%}")
    for name, g in sorted(hits.items()):
        print(f"  {name}: n={g['n']}, A={g['a'] / g['n']:.0%}, B={g['b'] / g['n']:.0%}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "outcomes.csv")
'''


def recall_summary(records) -> dict:
    """Per-query and equal-group Recall@1 from parsed rows (dicts)."""
    groups: dict[str, dict[str, int]] = {}
    for row in records:
        g = groups.setdefault(row["group"], {"a": 0, "b": 0, "n": 0})
        g["a"] += int(row["model_a_hit"])
        g["b"] += int(row["model_b_hit"])
        g["n"] += 1
    total = sum(g["n"] for g in groups.values())
    if not total:
        return {}
    summary = {"groups": groups, "total": total}
    for model in ("a", "b"):
        summary[f"{model}_per_query"] = sum(g[model] for g in groups.values()) / total
        summary[f"{model}_equal_groups"] = sum(g[model] / g["n"] for g in groups.values()) / len(groups)
    return summary
