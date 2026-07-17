"""Packet-local pytest config for integration tests (WP-05)."""


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "integration: tests that need the live demo warehouse (Postgres/DataHub)",
    )
