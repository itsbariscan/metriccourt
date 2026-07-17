"""MetricCourt DataHub write-back layer (WP-13).

Modules:

- :mod:`metriccourt.datahub.urns` — ALL URN construction/mapping (pure, no SDK).
- :mod:`metriccourt.datahub.client` — the adapter; the ONLY module that touches
  the acryl-datahub SDK.
- :mod:`metriccourt.datahub.writeback` — verdict -> metadata write-back.

This package intentionally has no eager re-exports: importing
``metriccourt.datahub.urns`` must stay possible without acryl-datahub
installed, while ``metriccourt.datahub.writeback`` raises ``ImportError``
when the SDK is missing (the CLI/orchestrator treat that as "layer not
installed").
"""
