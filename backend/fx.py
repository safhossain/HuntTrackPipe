"""Exchange rates for the Compensation number line.

Frankfurter (https://frankfurter.dev): the European Central Bank's daily reference rates, free
and without a key, from the public instance (``fx.base_url``). One request returns every rate
against EUR; the app converts between any two from that. The ECB publishes once per working day,
so the rates are cached in ``<applications_dir>/.htp_cache/fx_rates.json`` and refreshed at most
every ``REFRESH_AFTER``. When a refresh fails the cached rates are served, marked ``stale``; with
no cache at all, ``FxUnavailable``.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from pydantic import BaseModel

from .config import Settings

log = logging.getLogger("htp.fx")

CACHE_FILE = Path(".htp_cache") / "fx_rates.json"
REFRESH_AFTER = timedelta(hours=6)
_lock = threading.Lock()


class FxUnavailable(Exception):
    """No rates could be fetched and none are cached."""


class FxRates(BaseModel):
    base: str  # every rate is "units per 1 base"; the base itself is included as 1
    date: str  # the ECB's date for these rates
    rates: dict[str, float]
    fetched_at: str
    source: str = "European Central Bank reference rates, via Frankfurter"
    stale: bool = False  # the last refresh failed; these are older rates
    error: str | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _cache_path(cfg: Settings) -> Path:
    return cfg.applications_abs / CACHE_FILE


def _read_cache(path: Path) -> FxRates | None:
    try:
        return FxRates.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except Exception:  # a damaged cache is refetched
        log.warning("ignoring unreadable %s", path)
        return None


def fetch(cfg: Settings, client: httpx.Client | None = None) -> FxRates:
    """One call to Frankfurter for every rate against EUR."""
    url = f"{cfg.fx.base_url.rstrip('/')}/latest"
    own = client is None
    http = client or httpx.Client(timeout=cfg.fx.timeout_s, follow_redirects=True)
    try:
        r = http.get(url, params={"base": "EUR"})
        r.raise_for_status()
        body = r.json()
    finally:
        if own:
            http.close()
    rates = {str(k).upper(): float(v) for k, v in body["rates"].items() if float(v) > 0}
    base = str(body.get("base", "EUR")).upper()
    rates[base] = 1.0
    return FxRates(base=base, date=str(body["date"]), rates=dict(sorted(rates.items())), fetched_at=_now().isoformat())


def get_rates(cfg: Settings, client: httpx.Client | None = None, now: datetime | None = None) -> FxRates:
    """Cached rates, refreshed when older than REFRESH_AFTER."""
    path = _cache_path(cfg)
    with _lock:
        cached = _read_cache(path)
        if cached and (now or _now()) - datetime.fromisoformat(cached.fetched_at) < REFRESH_AFTER:
            return cached
        try:
            fresh = fetch(cfg, client)
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.warning("fx: could not fetch rates: %s", exc)
            if cached is None:
                raise FxUnavailable(f"Exchange rates are unavailable: {exc}") from exc
            return cached.model_copy(update={"stale": True, "error": str(exc)})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(fresh.model_dump(), indent=2), encoding="utf-8")
        log.info("fx: rates of %s fetched (%d currencies)", fresh.date, len(fresh.rates))
        return fresh
