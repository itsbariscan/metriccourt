#!/usr/bin/env python
"""WP-17 metric-divergence hunt — cluster same-metric models, diff pairwise.

Static-AST only (there is no `execution` layer). The pipeline is:

  load_assets(manifest)            → MetricAsset list  (WP-06 loader)
  filter to metric candidates      → name carries a metric token
  cluster_assets(...)              → connected components where an edge means
                                     "similar name AND shared upstream lineage"
  pick_canonical(cluster)          → the lineage-medoid (most central member)
  compare_asset_to_canonical(...)  → reason-coded DiffFindings per pair (WP-09)
  triage_scan_scope(...)           → isolate cross-cutting scan-scope filter
                                     divergences (a literal comparison on the
                                     cluster's shared base table) from the
                                     expected per-model content filters

The triage step is the honest core: two parallel sibling models legitimately
differ in their *content* predicates (each counts different events / URLs), so
the raw engine output is high-recall (dozens of P1 findings per pair). A
"scan-scope" predicate — a bare ``column <cmp> literal`` on a shared base
relation, no function wrapper, no subquery — is different in kind: it changes
*which rows of the shared source* the metric is computed over. When such a
predicate is present in only a minority of otherwise-parallel siblings, that is
a genuine, un-planted definition divergence worth a human's attention.

This module makes no claim that either definition is wrong; it surfaces
candidates for triage. Nothing here writes to ``src/``.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from metriccourt.analysis.extract import extract_semantics  # noqa: E402
from metriccourt.diff.engine import DiffContext, compare_asset_to_canonical  # noqa: E402
from metriccourt.domain import MetricSpec, VerdictStatus  # noqa: E402
from metriccourt.sources.dbt_manifest import load_assets  # noqa: E402

#: Business-metric name tokens. A model whose name contains one is a candidate.
METRIC_TOKENS: tuple[str, ...] = (
    "revenue", "arr", "mrr", "retention", "churn", "xmau", "smau", "mau",
    "dau", "wau", "active_user", "subscription", "pipeline", "seat",
    "conversion", "bookings", "nps", "ltv", "cac",
)

_WORD_RE = re.compile(r"[a-z]+")
#: A scan-scope predicate: bare/qualified column, a comparison operator, and a
#: literal (quoted string, number, TRUE/FALSE) — no function call, no subquery.
_SCAN_SCOPE_RE = re.compile(
    r"^[A-Za-z_][\w.]*\s*(=|>=|<=|<>|!=|<|>)\s*"
    r"('(?:''|[^'])*'|-?\d+(?:\.\d+)?|TRUE|FALSE|NULL)\s*$",
    re.IGNORECASE,
)


def metric_tokens(name: str) -> set[str]:
    low = name.lower()
    return {tok for tok in METRIC_TOKENS if tok in low}


def _words(name: str) -> set[str]:
    return set(_WORD_RE.findall(name.lower()))


def _name_sim(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / max(1, len(wa | wb))


def _upstreams(asset) -> frozenset[str]:
    return frozenset(asset.lineage.direct_upstreams)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass
class Cluster:
    """A set of models that appear to compute the same metric family."""

    token: str
    members: list  # list[MetricAsset]
    shared_upstreams: frozenset[str] = field(default_factory=frozenset)

    @property
    def size(self) -> int:
        return len(self.members)


def cluster_assets(
    assets,
    *,
    min_name_sim: float = 0.6,
    min_upstream_jac: float = 0.3,
    min_size: int = 2,
) -> list[Cluster]:
    """Group metric-candidate assets into same-metric clusters.

    An edge connects two candidates when their names are similar *and* their
    direct-upstream sets overlap; clusters are the connected components. Each
    component is tagged with the metric token its members most share.
    """
    candidates = [a for a in assets if metric_tokens(a.name)]

    parent: dict[str, str] = {a.asset_id: a.asset_id for a in candidates}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: str, y: str) -> None:
        parent[find(x)] = find(y)

    for i, a in enumerate(candidates):
        ua = _upstreams(a)
        for b in candidates[i + 1 :]:
            if metric_tokens(a.name) & metric_tokens(b.name) and (
                _name_sim(a.name, b.name) >= min_name_sim
                and _jaccard(ua, _upstreams(b)) >= min_upstream_jac
            ):
                union(a.asset_id, b.asset_id)

    groups: dict[str, list] = defaultdict(list)
    for a in candidates:
        groups[find(a.asset_id)].append(a)

    clusters: list[Cluster] = []
    for members in groups.values():
        if len(members) < min_size:
            continue
        shared = frozenset.intersection(*[_upstreams(m) for m in members]) if members else frozenset()
        token_counts = Counter(t for m in members for t in metric_tokens(m.name))
        token = token_counts.most_common(1)[0][0]
        clusters.append(Cluster(token=token, members=list(members), shared_upstreams=shared))

    clusters.sort(key=lambda c: (-c.size, c.token))
    return clusters


def pick_canonical(cluster: Cluster):
    """Return the lineage-medoid: the member most central in upstream overlap.

    Tie-break toward the shortest name (least version/variant suffixing), which
    is the most plausible "original" a divergent sibling drifted from.
    """
    members = cluster.members
    ups = {m.asset_id: _upstreams(m) for m in members}

    def centrality(m) -> float:
        return sum(_jaccard(ups[m.asset_id], ups[o.asset_id]) for o in members if o is not m)

    return max(members, key=lambda m: (centrality(m), -len(m.name), m.name))


def is_scan_scope_predicate(raw_sql: str) -> bool:
    """True for a bare ``column <cmp> literal`` predicate (no fn call/subquery).

    These change *which rows of a shared source* feed the metric — distinct in
    kind from per-model content filters (``REGEXP_LIKE``, ``LIKE``, subqueries).
    """
    text = " ".join(raw_sql.split())
    if "(" in text or "select " in text.lower():
        return False
    return bool(_SCAN_SCOPE_RE.match(text))


@dataclass
class TriagedFinding:
    canonical: str
    candidate: str
    reason_code: str
    severity: str
    minority_count: int  # members carrying this predicate, out of cluster size
    cluster_size: int
    fragment: str
    summary: str


def _semantics_for(cluster: Cluster, cache: dict):
    for m in cluster.members:
        if m.asset_id not in cache:
            cache[m.asset_id] = extract_semantics(m, None)
    return {m.asset_id: cache[m.asset_id] for m in cluster.members}


def triage_scan_scope(cluster: Cluster, sem_cache: dict) -> list[TriagedFinding]:
    """Isolate minority scan-scope filter divergences within a cluster.

    A scan-scope predicate held by a *strict minority* of the cluster's members
    is the honest signal: parallel siblings that scope the shared source
    differently. Per-model content filters and predicates shared by everyone
    are excluded.
    """
    sems = _semantics_for(cluster, sem_cache)
    parseable = {aid: s for aid, s in sems.items() if s.parse_ok}
    if len(parseable) < 2:
        return []

    # How many members carry each scan-scope predicate key?
    holders: dict[str, set[str]] = defaultdict(set)
    fragment_of: dict[str, str] = {}
    for aid, s in parseable.items():
        for fact in s.filters:
            if is_scan_scope_predicate(fact.raw_sql):
                holders[fact.key].add(aid)
                fragment_of.setdefault(fact.key, fact.raw_sql)

    n = len(parseable)
    minority = {
        key
        for key, who in holders.items()
        if 0 < len(who) < n and len(who) <= n / 2
    }
    if not minority:
        return []

    canonical = pick_canonical(cluster)
    ctx = DiffContext(metric=MetricSpec(name=""))
    name_of = {m.asset_id: m.name for m in cluster.members}

    out: list[TriagedFinding] = []
    canon_sem = parseable.get(canonical.asset_id)
    if canon_sem is None:
        return []
    for aid, cand_sem in parseable.items():
        if aid == canonical.asset_id:
            continue
        verdict = compare_asset_to_canonical(canon_sem, cand_sem, ctx)
        for f in verdict.findings:
            for frag in (f.candidate_fragment, f.canonical_fragment):
                if not frag or not is_scan_scope_predicate(frag):
                    continue
                key = _predicate_key_of(frag, parseable)
                if key in minority:
                    out.append(
                        TriagedFinding(
                            canonical=name_of[canonical.asset_id],
                            candidate=name_of[aid],
                            reason_code=str(f.reason_code),
                            severity=f.severity,
                            minority_count=len(holders[key]),
                            cluster_size=n,
                            fragment=frag,
                            summary=f.deterministic_summary,
                        )
                    )
    # dedupe by (candidate, fragment)
    seen: set[tuple[str, str]] = set()
    deduped: list[TriagedFinding] = []
    for tf in out:
        sig = (tf.candidate, tf.fragment)
        if sig not in seen:
            seen.add(sig)
            deduped.append(tf)
    return deduped


def _predicate_key_of(fragment: str, parseable: dict) -> str | None:
    for s in parseable.values():
        for fact in s.filters:
            if fact.raw_sql == fragment:
                return fact.key
    return None


def run(manifest_path: Path, dialect: str) -> dict:
    """Cluster + pairwise-diff sweep. Returns a JSON-able report."""
    assets = load_assets(manifest_path, dialect)
    clusters = cluster_assets(assets)

    sem_cache: dict = {}
    findings: list[TriagedFinding] = []
    for cluster in clusters:
        findings.extend(triage_scan_scope(cluster, sem_cache))

    return {
        "manifest": str(manifest_path),
        "dialect": dialect,
        "models_seen": len(assets),
        "metric_candidates": sum(1 for a in assets if metric_tokens(a.name)),
        "clusters": len(clusters),
        "cluster_summary": [
            {"token": c.token, "size": c.size, "members": [m.name for m in c.members]}
            for c in clusters
        ],
        "triaged_findings": [
            {
                "canonical": f.canonical,
                "candidate": f.candidate,
                "reason_code": f.reason_code,
                "severity": f.severity,
                "minority": f"{f.minority_count}/{f.cluster_size}",
                "fragment": f.fragment,
                "summary": f.summary,
            }
            for f in findings
        ],
    }


def _materialize(manifest_path: Path, scratch: Path) -> Path:
    if manifest_path.suffix != ".gz":
        return manifest_path
    target = scratch / manifest_path.name[: -len(".gz")]
    with gzip.open(manifest_path, "rb") as src, target.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--dialect", default="snowflake")
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as tmp:
        manifest = _materialize(args.manifest, Path(tmp))
        report = run(manifest, args.dialect)

    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"models={report['models_seen']} candidates={report['metric_candidates']} "
          f"clusters={report['clusters']} triaged_findings={len(report['triaged_findings'])}")
    for f in report["triaged_findings"]:
        print(f"  [{f['reason_code']} {f['minority']}] {f['candidate']}: {f['fragment']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
