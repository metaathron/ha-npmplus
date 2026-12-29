"""Tests for pure helper functions (no Home Assistant instance needed)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from custom_components.npmplus.config_flow import _normalize_host
from custom_components.npmplus.coordinator import (
    CertificateData,
    _build_summary,
    _extract_server_version,
    _next_certificate_expiration,
)
from custom_components.npmplus.entity import unique_domain_slug


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("npm.local", "npm.local"),
        ("  npm.local  ", "npm.local"),
        ("https://npm.local", "npm.local"),
        ("https://npm.local/", "npm.local"),
        ("npm.local:81", "npm.local"),
        ("https://npm.local:81/admin", "npm.local"),
        ("192.168.1.10", "192.168.1.10"),
        ("[2001:db8::1]", "[2001:db8::1]"),
        ("[2001:db8::1]:81", "[2001:db8::1]"),
        ("https://[2001:db8::1]:81/x", "[2001:db8::1]"),
        ("2001:db8::1", "[2001:db8::1]"),
    ],
)
def test_normalize_host(raw: str, expected: str) -> None:
    assert _normalize_host(raw) == expected


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ({"version": "2026-07-24-r1-a30a954-2.15.1"}, "2026-07-24-r1-a30a954-2.15.1"),
        ({"version": {"major": 2, "minor": 11, "revision": 3}}, "2.11.3"),
        ({"version": {"major": 2, "minor": 11}}, "2.11"),
        ({"version": {"minor": 11}}, None),
        ({"version": ""}, None),
        ({"version": 5}, None),
        ({}, None),
        (None, None),
    ],
)
def test_extract_server_version(status, expected) -> None:
    assert _extract_server_version(status) == expected


def _cert(cert_id: int, days: float | None, provider: str = "letsencrypt"):
    expires = None if days is None else datetime.now(UTC) + timedelta(days=days)
    return CertificateData(
        id=cert_id,
        nice_name=f"cert{cert_id}",
        domain_names=[f"c{cert_id}.example.com"],
        provider=provider,
        expires_on=expires,
    )


def test_certificate_is_renewable() -> None:
    assert _cert(1, 30).is_renewable
    assert not _cert(2, 30, provider="other").is_renewable
    assert _cert(3, 30, "acme").is_renewable
    assert not _cert(4, 30, "mtls").is_renewable


def test_build_summary_certificate_buckets_are_cumulative() -> None:
    certs = {
        1: _cert(1, 5.5),  # within 7 and 14 days
        2: _cert(2, 10.5),  # within 14 days only
        3: _cert(3, 60),  # fine
        4: _cert(4, -2),  # expired
        5: _cert(5, None),  # no expiry info, ignored
    }
    summary = _build_summary({}, {}, {}, {}, certs, {})
    assert summary.certificates_expiring_7d == 1
    assert summary.certificates_expiring_14d == 2
    assert summary.certificates_expired == 1


def test_build_summary_counts_enabled_and_disabled() -> None:
    hosts = {
        1: SimpleNamespace(enabled=True),
        2: SimpleNamespace(enabled=False),
        3: SimpleNamespace(enabled=True),
    }
    access_lists = {1: SimpleNamespace()}
    summary = _build_summary(hosts, {}, {}, {}, {}, access_lists)
    assert summary.proxy_hosts_total == 3
    assert summary.proxy_hosts_enabled == 2
    assert summary.proxy_hosts_disabled == 1
    assert summary.streams_total == 0
    assert summary.access_lists_total == 1


def test_next_certificate_expiration() -> None:
    certs = {
        1: _cert(1, 30),
        2: _cert(2, 3),
        3: _cert(3, -1),  # already expired, ignored
        4: _cert(4, None),
    }
    assert _next_certificate_expiration(certs) == certs[2].expires_on
    assert _next_certificate_expiration({}) is None
    assert _next_certificate_expiration({3: _cert(3, -1)}) is None


def _hosts(**domains: str) -> dict[int, SimpleNamespace]:
    return {
        int(key.removeprefix("h")): SimpleNamespace(primary_domain=value)
        for key, value in domains.items()
    }


def test_unique_domain_slug_plain() -> None:
    hosts = _hosts(h1="a.example.com", h2="b.example.com")
    assert unique_domain_slug(hosts, 1) == "a_example_com"
    assert unique_domain_slug(hosts, 2) == "b_example_com"


def test_unique_domain_slug_disambiguates_collisions() -> None:
    hosts = _hosts(h1="a.example.com", h2="a_example.com", h3="other.com")
    assert unique_domain_slug(hosts, 1) == "a_example_com_1"
    assert unique_domain_slug(hosts, 2) == "a_example_com_2"
    assert unique_domain_slug(hosts, 3) == "other_com"


def test_unique_domain_slug_unknown_id() -> None:
    assert unique_domain_slug({}, 42) == "host_42"
