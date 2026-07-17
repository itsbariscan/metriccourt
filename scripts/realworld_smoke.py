#!/usr/bin/env python
"""WP-10 real-world normalize smoke runner.

Runs the WP-06 manifest loader (``load_assets`` + ``build_schema_dict``) and
the WP-07 normalizer (``normalize``) over every model of a real dbt
manifest.json and reports an error taxonomy. Diff engine (WP-09) is NOT
involved — this is a normalize-only smoke.

Guarantee: no unhandled exception escapes the runner. Every model runs inside
its own try/except; unexpected exceptions become ``crash:<ExceptionClass>``
taxonomy entries instead of aborting the sweep.

Usage:
    python scripts/realworld_smoke.py MANIFEST[.json|.json.gz] \
        --dialect snowflake [--json stats.json] [--md report.md] \
        [--limit N] [--only MODEL_UNIQUE_ID] [--max-examples K]

Taxonomy categories:
    parse_ok             normalize() returned a NormalizedTree
    loader_unrenderable  loader flagged metriccourt_unrenderable (jinja left)
    empty_sql            loader produced empty SQL without the flag
    bailout:<class>      normalize() returned BailOut (classed by reason)
    crash:<ExcClass>     unexpected exception escaped normalize()
"""

from __future__ import annotations

import argparse
import gzip
import json
import shutil
import sys
import tempfile
import traceback
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from metriccourt.analysis.normalize import BailOut, normalize  # noqa: E402
from metriccourt.sources.dbt_manifest import build_schema_dict, load_assets  # noqa: E402

_BAILOUT_CLASSES: tuple[tuple[str, str], ...] = (
    ("unparseable SQL", "unparseable_sql"),
    ("qualify failed", "qualify_failed"),
    ("set operation", "set_operation"),
    ("window function", "window_function"),
    ("LATERAL", "lateral"),
    ("recursive CTE", "recursive_cte"),
    ("CTE", "cte_depth"),
    ("predicate normalization failed", "predicate_normalization_failed"),
)


def classify_bailout(reason: str) -> str:
    for needle, label in _BAILOUT_CLASSES:
        if needle.lower() in reason.lower():
            return label
    return "other"


def materialize_manifest(manifest_path: Path, scratch_dir: Path) -> Path:
    """Return a plain-JSON path for *manifest_path*, gunzipping if needed."""
    if manifest_path.suffix != ".gz":
        return manifest_path
    target = scratch_dir / manifest_path.name[: -len(".gz")]
    with gzip.open(manifest_path, "rb") as src, target.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    return target


def run_smoke(
    manifest_path: Path,
    dialect: str,
    *,
    limit: int | None = None,
    only: str | None = None,
    max_examples: int = 3,
) -> dict:
    """Sweep every model in the manifest through load_assets + normalize.

    Never raises for a per-model failure; returns a stats dict.
    """
    stats: dict = {
        "manifest": str(manifest_path),
        "dialect": dialect,
        "models_seen": 0,
        "counts": {},
        "bailout_reasons": {},
        "crash_classes": {},
        "examples": {},
    }

    try:
        assets = load_assets(manifest_path, dialect)
    except Exception as exc:  # manifest-level failure: report, don't raise
        stats["manifest_error"] = f"{type(exc).__name__}: {exc}"
        return stats

    try:
        schema = build_schema_dict(manifest_path)
        # Real manifests carry column metadata only for documented relations.
        # An empty-column entry makes sqlglot's qualify fail hard ("Table must
        # have at least one column"), which is strictly worse than the relation
        # being absent — prune them and keep only documented relations.
        schema = {relation: cols for relation, cols in schema.items() if cols} or None
    except Exception as exc:
        schema = None
        stats["schema_error"] = f"{type(exc).__name__}: {exc}"

    if only is not None:
        assets = [a for a in assets if a.asset_id == only or a.name == only]
    if limit is not None:
        assets = assets[:limit]

    counts: Counter[str] = Counter()
    bailout_reasons: Counter[str] = Counter()
    crash_classes: Counter[str] = Counter()
    examples: dict[str, list[dict]] = defaultdict(list)
    parse_ok_partial = 0

    def note(category: str, asset_id: str, detail: str) -> None:
        if len(examples[category]) < max_examples:
            examples[category].append({"model": asset_id, "detail": detail[:300]})

    for asset in assets:
        stats["models_seen"] += 1
        try:
            if asset.meta.get("metriccourt_unrenderable"):
                counts["loader_unrenderable"] += 1
                note(
                    "loader_unrenderable",
                    asset.asset_id,
                    str(asset.meta.get("metriccourt_loader_error", "unrendered jinja")),
                )
                continue
            if not asset.compiled_sql.strip():
                counts["empty_sql"] += 1
                note("empty_sql", asset.asset_id, "loader produced empty SQL")
                continue

            result = normalize(asset.compiled_sql, asset.dialect, schema)

            if isinstance(result, BailOut):
                label = classify_bailout(result.reason)
                counts[f"bailout:{label}"] += 1
                bailout_reasons[label] += 1
                note(f"bailout:{label}", asset.asset_id, result.reason)
            else:
                counts["parse_ok"] += 1
                # Honesty note: a model that only normalized after degrading on
                # an incomplete schema is parse-ok but lower-trust. Tracked
                # alongside parse_ok (a sub-count, not its own bucket) so the
                # counts still partition models one-to-one.
                if getattr(result, "confidence", "full") == "partial":
                    parse_ok_partial += 1
                    note("parse_ok_partial", asset.asset_id, result.normalized_sql)
        except Exception as exc:  # the taxonomy net — never escapes
            crash_class = type(exc).__name__
            counts[f"crash:{crash_class}"] += 1
            crash_classes[crash_class] += 1
            first_line = str(exc).splitlines()[0] if str(exc) else ""
            note(
                f"crash:{crash_class}",
                asset.asset_id,
                f"{first_line} | {traceback.format_exc(limit=1).splitlines()[-1]}",
            )

    stats["counts"] = dict(counts)
    stats["parse_ok_partial"] = parse_ok_partial
    stats["bailout_reasons"] = dict(bailout_reasons)
    stats["crash_classes"] = dict(crash_classes)
    stats["examples"] = {k: v for k, v in examples.items()}

    total = stats["models_seen"]
    if total:
        stats["pct_parse_ok"] = round(100.0 * counts["parse_ok"] / total, 2)
        stats["pct_parse_ok_partial"] = round(100.0 * parse_ok_partial / total, 2)
        stats["pct_bailout"] = round(
            100.0 * sum(v for k, v in counts.items() if k.startswith("bailout:")) / total, 2
        )
        stats["pct_unrenderable"] = round(100.0 * counts["loader_unrenderable"] / total, 2)
        stats["pct_crash"] = round(
            100.0 * sum(v for k, v in counts.items() if k.startswith("crash:")) / total, 2
        )
    return stats


def render_markdown(stats: dict) -> str:
    lines = [
        f"# Normalize smoke: `{stats['manifest']}`",
        "",
        f"- dialect: `{stats['dialect']}`",
        f"- models seen: **{stats['models_seen']}**",
    ]
    if "manifest_error" in stats:
        lines.append(f"- MANIFEST ERROR: `{stats['manifest_error']}`")
        return "\n".join(lines) + "\n"
    for key in (
        "pct_parse_ok",
        "pct_parse_ok_partial",
        "pct_bailout",
        "pct_unrenderable",
        "pct_crash",
    ):
        if key in stats:
            lines.append(f"- {key}: **{stats[key]}%**")
    lines += ["", "## Counts", ""]
    for category, count in sorted(stats["counts"].items(), key=lambda kv: -kv[1]):
        lines.append(f"- `{category}`: {count}")
    if stats["examples"]:
        lines += ["", "## Examples", ""]
        for category, items in sorted(stats["examples"].items()):
            lines.append(f"### {category}")
            for item in items:
                lines.append(f"- `{item['model']}` — {item['detail']}")
            lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--dialect", default="snowflake")
    parser.add_argument("--json", type=Path, default=None, help="write stats JSON here")
    parser.add_argument("--md", type=Path, default=None, help="write markdown report here")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--only", default=None, help="single model unique_id or name (repro mode)")
    parser.add_argument("--max-examples", type=int, default=3)
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as tmp:
        manifest = materialize_manifest(args.manifest, Path(tmp))
        stats = run_smoke(
            manifest,
            args.dialect,
            limit=args.limit,
            only=args.only,
            max_examples=args.max_examples,
        )

    if args.json:
        args.json.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    markdown = render_markdown(stats)
    if args.md:
        args.md.write_text(markdown, encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
