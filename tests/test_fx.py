"""Exchange rates (backend/fx.py): fetched from Frankfurter, cached, served stale when offline."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import fx
from backend.main import app
from scripts.dev import fake_providers


def _client(calls: list[str], rates: dict | None = None, fail: bool = False) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if fail:
            return httpx.Response(503, json={"message": "down"})
        return httpx.Response(200, json={"amount": 1.0, "base": "EUR", "date": "2026-12-15", "rates": rates or {"CAD": 1.5, "USD": 1.08}})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_rates_are_fetched_once_and_cached(env):
    calls: list[str] = []
    rates = fx.get_rates(env, _client(calls))
    assert calls == ["http://127.0.0.1:9/v1/latest?base=EUR"]
    assert rates.base == "EUR" and rates.date == "2026-12-15"
    assert rates.rates == {"CAD": 1.5, "EUR": 1.0, "USD": 1.08}  # the base is included
    assert (env.applications_abs / ".htp_cache" / "fx_rates.json").exists()
    assert fx.get_rates(env, _client(calls)).rates == rates.rates
    assert len(calls) == 1  # served from the cache


def test_old_rates_are_refreshed_and_kept_when_offline(env):
    calls: list[str] = []
    fx.get_rates(env, _client(calls))
    later = datetime.now(timezone.utc) + fx.REFRESH_AFTER + timedelta(minutes=1)
    fresh = fx.get_rates(env, _client(calls, rates={"CAD": 1.6}), now=later)
    assert len(calls) == 2 and fresh.rates["CAD"] == 1.6 and not fresh.stale

    even_later = later + fx.REFRESH_AFTER + timedelta(minutes=1)
    stale = fx.get_rates(env, _client(calls, fail=True), now=even_later)
    assert stale.stale and stale.rates["CAD"] == 1.6 and "503" in (stale.error or "")


def test_no_rates_at_all_is_an_error(env):
    with pytest.raises(fx.FxUnavailable):
        fx.get_rates(env, _client([], fail=True))


def test_rates_endpoint(env, monkeypatch):
    with TestClient(app) as client:
        # Offline with nothing cached (conftest points fx at a closed port).
        r = client.get("/api/fx/rates")
        assert r.status_code == 503 and "unavailable" in r.json()["detail"]
        monkeypatch.setattr(fx, "fetch", lambda cfg, client=None: fx.FxRates(
            base="EUR", date="2026-12-15", rates={"EUR": 1.0, "CAD": 1.5}, fetched_at=datetime.now(timezone.utc).isoformat()))
        r = client.get("/api/fx/rates")
        assert r.status_code == 200 and r.json()["rates"] == {"EUR": 1.0, "CAD": 1.5}


def test_sandbox_fake_satisfies_the_real_client(env, monkeypatch):
    server = fake_providers.start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    env.fx.base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    try:
        rates = fx.fetch(env)
    finally:
        server.shutdown()
    assert rates.rates["CAD"] == fake_providers.FX_RATES["CAD"] and rates.rates["EUR"] == 1.0
