"""eBay Browse API valuation provider.

Per brief §8, eBay *sold* data isn't freely available, so this estimates value
from **active** listings: it pulls asking prices for the item's search query
via the Browse API (free, OAuth client-credentials), takes a trimmed median,
and applies a discount factor — recorded as ``ebay_active`` so the UI never
pretends it's a real sold comp.

Defensive by contract: per-call rate limiting, retries with backoff on
transient errors, and graceful failure (returns ``None`` rather than raising,
so a batch ``revalue`` never dies on one bad item).
"""

from __future__ import annotations

import base64
import logging
import time
from decimal import Decimal
from typing import Optional

from ..config import Settings, get_settings
from ..models import Item, ValuationSource
from .base import ValuationProvider, ValuationResult
from .compute import estimate_from_prices

log = logging.getLogger("vault.valuation.ebay")

OAUTH_SCOPE = "https://api.ebay.com/oauth/api_scope"
SEARCH_LIMIT = 50
MAX_RETRIES = 3


class EbayProvider(ValuationProvider):
    name = "ebay"

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        min_interval: float = 0.5,
        timeout: float = 20.0,
    ) -> None:
        self.settings = settings or get_settings()
        self.discount = self.settings.value_discount
        self.min_interval = min_interval
        self.timeout = timeout
        self._token: Optional[str] = None
        self._token_expiry: float = 0.0
        self._last_call: float = 0.0

    @property
    def configured(self) -> bool:
        return self.settings.ebay_configured

    # ----------------------------------------------------------------- HTTP --
    def _client(self):
        import httpx  # imported lazily so the package works without web extras

        return httpx.Client(timeout=self.timeout)

    def _get_token(self) -> str:
        now = time.monotonic()
        if self._token and now < self._token_expiry:
            return self._token

        creds = f"{self.settings.ebay_app_id}:{self.settings.ebay_cert_id}"
        auth = base64.b64encode(creds.encode()).decode()
        with self._client() as client:
            resp = client.post(
                self.settings.ebay_oauth_url,
                headers={
                    "Authorization": f"Basic {auth}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data={"grant_type": "client_credentials", "scope": OAUTH_SCOPE},
            )
        resp.raise_for_status()
        payload = resp.json()
        self._token = payload["access_token"]
        # Refresh a minute early to avoid edge-of-expiry failures.
        self._token_expiry = now + float(payload.get("expires_in", 7200)) - 60
        return self._token

    def _rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_call
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_call = time.monotonic()

    def _fetch_active_prices(self, query: str) -> list[Decimal]:
        """Return asking prices (USD) for active listings matching ``query``.

        Retries transient failures (429/5xx/network) with exponential backoff.
        Separated from :meth:`get_valuation` so it can be stubbed in tests.
        """
        import httpx

        token = self._get_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "X-EBAY-C-MARKETPLACE-ID": self.settings.ebay_marketplace,
        }
        params = {"q": query, "limit": str(SEARCH_LIMIT)}

        for attempt in range(MAX_RETRIES):
            self._rate_limit()
            try:
                with self._client() as client:
                    resp = client.get(
                        self.settings.ebay_browse_url, headers=headers, params=params
                    )
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        "transient", request=resp.request, response=resp
                    )
                resp.raise_for_status()
                return _extract_prices(resp.json())
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                if attempt == MAX_RETRIES - 1:
                    raise
                backoff = 2 ** attempt
                log.warning("eBay fetch failed (attempt %d), retrying in %ds: %s",
                            attempt + 1, backoff, exc)
                time.sleep(backoff)
        return []

    # ------------------------------------------------------------- contract --
    def get_valuation(self, item: Item) -> Optional[ValuationResult]:
        if not self.configured:
            return None
        query = (item.search_query or item.name or "").strip()
        if not query:
            return None
        try:
            prices = self._fetch_active_prices(query)
        except Exception as exc:  # noqa: BLE001 - graceful by contract
            log.warning("eBay valuation failed for item %s (%r): %s", item.id, query, exc)
            return None

        est = estimate_from_prices(prices, discount=self.discount)
        if est is None:
            return None
        notes = (
            f"trimmed median ${est.raw_median} of {est.sample_size} active "
            f"listing(s) × {est.discount} discount"
        )
        return ValuationResult(
            value=est.adjusted,
            low=est.low,
            high=est.high,
            source=ValuationSource.ebay_active,
            sample_size=est.sample_size,
            notes=notes,
        )


def _extract_prices(payload: dict) -> list[Decimal]:
    """Pull USD asking prices out of a Browse ``item_summary/search`` response.

    Prefers fixed-price listings (true asking prices); falls back to all
    priced listings if no fixed-price ones are present.
    """
    summaries = payload.get("itemSummaries") or []
    fixed: list[Decimal] = []
    other: list[Decimal] = []
    for s in summaries:
        price = (s.get("price") or {})
        value = price.get("value")
        currency = price.get("currency")
        if value is None or (currency and currency != "USD"):
            continue
        try:
            dec = Decimal(str(value))
        except Exception:
            continue
        if dec <= 0:
            continue
        options = s.get("buyingOptions") or []
        if "FIXED_PRICE" in options:
            fixed.append(dec)
        else:
            other.append(dec)
    return fixed or other
