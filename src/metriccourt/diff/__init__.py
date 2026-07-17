"""Deterministic diff engine: proves how a candidate diverges from canonical.

Public surface: :class:`~metriccourt.diff.engine.DiffContext` and
:func:`~metriccourt.diff.engine.compare_asset_to_canonical`.
"""

from metriccourt.diff.engine import DiffContext, compare_asset_to_canonical

__all__ = ["DiffContext", "compare_asset_to_canonical"]
