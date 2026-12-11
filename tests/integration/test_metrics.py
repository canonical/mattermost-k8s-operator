#!/usr/bin/env python3

# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Integration tests for the Mattermost metrics endpoints."""

import logging
import time

import jubilant
import pytest
import requests

from .conftest import JUJU_WAIT_TIMEOUT, MATTERMOST_PORT

logger = logging.getLogger(__name__)

PROMETHEUS_APP = "prometheus-k8s"
PROMETHEUS_PORT = 9090
PROMETHEUS_CHANNEL = "3.14/stable"
TARGET_WAIT_TIMEOUT = 180
TARGET_POLL_INTERVAL = 5
REQUEST_TIMEOUT = 10


def _unit_address(juju: jubilant.Juju, app: str) -> str:
    """Return the pod IP of the application's unit 0."""
    return juju.status().apps[app].units[f"{app}/0"].address


def _prometheus_address(juju: jubilant.Juju) -> str:
    """Return the Prometheus HTTP API base URL."""
    return f"http://{_unit_address(juju, PROMETHEUS_APP)}:{PROMETHEUS_PORT}"


def _active_targets(prometheus_address: str) -> list[dict]:
    """Return Prometheus active targets."""
    response = requests.get(
        f"{prometheus_address}/api/v1/targets",
        params={"state": "active"},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()["data"]["activeTargets"]


def _wait_for_target(prometheus_address: str, expected_scrape_url: str) -> dict:
    """Poll Prometheus until the expected scrape target is up."""
    deadline = time.monotonic() + TARGET_WAIT_TIMEOUT
    last_target = None
    last_error: Exception | None = None
    observed_urls: list[str] = []
    while time.monotonic() < deadline:
        try:
            targets = _active_targets(prometheus_address)
        except (requests.RequestException, ValueError, KeyError) as exc:
            last_error = exc
            time.sleep(TARGET_POLL_INTERVAL)
            continue

        observed_urls = [target.get("scrapeUrl", "") for target in targets]
        for target in targets:
            if target.get("scrapeUrl") == expected_scrape_url:
                last_target = target
                if target.get("health") == "up":
                    return target
        time.sleep(TARGET_POLL_INTERVAL)

    pytest.fail(
        f"Prometheus did not report {expected_scrape_url} as up within "
        f"{TARGET_WAIT_TIMEOUT}s; last target: {last_target}; "
        f"observed scrape URLs: {observed_urls}; last error: {last_error}"
    )


@pytest.mark.abort_on_fail
def test_metrics_endpoints(
    app: str,
    juju: jubilant.Juju,
    mattermost_address: str,
    mattermost_unit_address: str,
    mattermost_metrics_address: str,
) -> None:
    """Check that Prometheus scrapes Mattermost on :8067, not :8080.

    arrange: The charm is deployed and active with postgresql.
    act: Deploy prometheus-k8s, relate through metrics-endpoint, and query
        both metrics URLs directly.
    assert: Prometheus has an up target at :8067/metrics, exposes
        mattermost_* series, :8067 is Prometheus exposition, and :8080 is
        not.
    """
    if PROMETHEUS_APP not in juju.status().apps:
        juju.deploy(PROMETHEUS_APP, channel=PROMETHEUS_CHANNEL, trust=True)

    juju.wait(
        lambda status: jubilant.all_active(status, PROMETHEUS_APP),
        timeout=JUJU_WAIT_TIMEOUT,
    )

    if not juju.status().apps[app].relations.get("metrics-endpoint"):
        juju.integrate(f"{app}:metrics-endpoint", f"{PROMETHEUS_APP}:metrics-endpoint")

    juju.wait(
        lambda status: jubilant.all_active(status, app, PROMETHEUS_APP),
        timeout=JUJU_WAIT_TIMEOUT,
    )

    prometheus_address = _prometheus_address(juju)
    expected_scrape_url = f"{mattermost_metrics_address}/metrics"
    target = _wait_for_target(prometheus_address, expected_scrape_url)

    assert target["health"] == "up"
    assert not target.get("lastError")
    assert target["labels"].get("juju_application") == app

    expected_web_url = f"http://{mattermost_unit_address}:{MATTERMOST_PORT}/metrics"
    assert not any(
        item.get("scrapeUrl") == expected_web_url for item in _active_targets(prometheus_address)
    ), f"Prometheus is scraping the web app at {expected_web_url}"

    query = f'count({{__name__=~"mattermost_.*",juju_application="{app}"}})'
    response = requests.get(
        f"{prometheus_address}/api/v1/query",
        params={"query": query},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    result = response.json()["data"]["result"]
    assert result, f"Prometheus returned no mattermost_* series for {app}"
    assert float(result[0]["value"][1]) > 0

    try:
        metrics_response = requests.get(expected_scrape_url, timeout=REQUEST_TIMEOUT)
    except requests.ConnectionError, requests.Timeout:
        logger.info(
            "Runner cannot reach %s directly; the Prometheus target is the scrape proof",
            expected_scrape_url,
        )
    else:
        content_type = metrics_response.headers.get("Content-Type", "")
        assert metrics_response.status_code == 200, (
            f"{expected_scrape_url}: HTTP {metrics_response.status_code}"
        )
        assert content_type.startswith("text/plain"), (
            f"{expected_scrape_url}: Content-Type={content_type!r}"
        )
        assert "# HELP" in metrics_response.text, (
            f"{expected_scrape_url}: no Prometheus HELP lines"
        )
        assert "mattermost_" in metrics_response.text, (
            f"{expected_scrape_url}: no mattermost_* series"
        )

    web_url = f"{mattermost_address}/metrics"
    web_response = requests.get(web_url, timeout=REQUEST_TIMEOUT)
    content_type = web_response.headers.get("Content-Type", "")
    assert web_response.status_code == 200, f"{web_url}: HTTP {web_response.status_code}"
    assert content_type.startswith("text/html"), f"{web_url}: Content-Type={content_type!r}"
    assert "<!doctype html>" in web_response.text, f"{web_url}: not the web app"
    assert "# HELP" not in web_response.text, f"{web_url}: returned Prometheus metrics"
