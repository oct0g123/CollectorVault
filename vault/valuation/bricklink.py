"""BrickLink price-guide valuation provider (Lego).

BrickLink exposes a proper price-guide API with **real sold data** — far more
reliable than eBay active-listing estimates — so it's preferred for Lego when
configured (see :class:`AutoProvider`). Auth is OAuth 1.0a (HMAC-SHA1) with a
consumer key/secret and an access token/secret, all from a free BrickLink API
registration.

Like the eBay provider, this is defensive: rate limiting, retries with backoff,
and graceful failure (returns ``None`` rather than raising).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
import urllib.parse
import uuid
from decimal import Decimal
from typing import Optional

from ..config import Settings, get_settings
from ..models import Category, Item, ValuationSource
from .base import ValuationProvider, ValuationResult

log = logging.getLogger("vault.valuation.bricklink")

API_BASE = "https://api.bricklink.com/api/store/v1"
MAX_RETRIES = 3


def _enc(s) -> str:
    return urllib.parse.quote(str(s), safe="~")


def oauth1_header(
    method: str,
    url: str,
    query: dict,
    consumer_key: str,
    consumer_secret: str,
    token: str,
    token_secret: str,
    *,
    nonce: Optional[str] = None,
    timestamp: Optional[str] = None,
) -> str:
    """Build an OAuth 1.0a ``Authorization`` header (HMAC-SHA1).

    ``url`` must be the bare endpoint (no query string); ``query`` holds the
    query parameters, which participate in the signature.
    """
    oauth = {
        "oauth_consumer_key": consumer_key,
        "oauth_token": token,
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": timestamp or str(int(time.time())),
        "oauth_nonce": nonce or uuid.uuid4().hex,
        "oauth_version": "1.0",
    }
    all_params = {**query, **oauth}
    param_str = "&".join(f"{_enc(k)}={_enc(v)}" for k, v in sorted(all_params.items()))
    base = "&".join([method.upper(), _enc(url), _enc(param_str)])
    signing_key = f"{_enc(consumer_secret)}&{_enc(token_secret)}"
    digest = hmac.new(signing_key.encode(), base.encode(), hashlib.sha1).digest()
    oauth["oauth_signature"] = base64.b64encode(digest).decode()
    return "OAuth " + ", ".join(f'{_enc(k)}="{_enc(v)}"' for k, v in sorted(oauth.items()))


def normalize_set_number(set_number: str) -> str:
    """BrickLink set item-numbers carry a variant suffix (e.g. ``75192-1``).
    Append ``-1`` when the stored set number lacks one."""
    s = (set_number or "").strip()
    return s if "-" in s else f"{s}-1"


class BrickLinkProvider(ValuationProvider):
    name = "bricklink"

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        min_interval: float = 0.5,
        timeout: float = 20.0,
        guide_type: str = "sold",
    ) -> None:
        self.settings = settings or get_settings()
        self.min_interval = min_interval
        self.timeout = timeout
        self.guide_type = guide_type  # "sold" (realized) or "stock" (for sale)
        self._last_call = 0.0

    @property
    def configured(self) -> bool:
        return self.settings.bricklink_configured

    def _client(self):
        import httpx

        return httpx.Client(timeout=self.timeout)

    def _rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_call
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_call = time.monotonic()

    def _fetch_price_guide(self, set_no: str, new_or_used: str) -> Optional[dict]:
        """Fetch the price-guide ``data`` block for a set, or ``None``.

        Retries transient failures with backoff. Separated for testability.
        """
        import httpx

        s = self.settings
        url = f"{API_BASE}/items/SET/{normalize_set_number(set_no)}/price"
        query = {
            "guide_type": self.guide_type,
            "new_or_used": new_or_used,
            "currency_code": s.currency,
        }
        header = oauth1_header(
            "GET", url, query,
            s.bricklink_consumer_key, s.bricklink_consumer_secret,
            s.bricklink_token, s.bricklink_token_secret,
        )

        for attempt in range(MAX_RETRIES):
            self._rate_limit()
            try:
                with self._client() as client:
                    resp = client.get(url, params=query, headers={"Authorization": header})
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise httpx.HTTPStatusError("transient", request=resp.request, response=resp)
                resp.raise_for_status()
                payload = resp.json()
                return payload.get("data")
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                if attempt == MAX_RETRIES - 1:
                    raise
                backoff = 2 ** attempt
                log.warning("BrickLink fetch failed (attempt %d), retrying in %ds: %s",
                            attempt + 1, backoff, exc)
                time.sleep(backoff)
        return None

    def get_valuation(self, item: Item) -> Optional[ValuationResult]:
        if not self.configured:
            return None
        if item.category != Category.lego or not item.lego_details:
            return None
        set_no = item.lego_details.set_number
        if not set_no:
            return None

        # Sealed → new, anything else → used.
        condition = item.lego_details.condition
        new_or_used = "N" if (condition is None or condition.value == "sealed") else "U"

        try:
            data = self._fetch_price_guide(set_no, new_or_used)
        except Exception as exc:  # noqa: BLE001 - graceful by contract
            log.warning("BrickLink valuation failed for item %s (set %s): %s",
                        item.id, set_no, exc)
            return None

        return _result_from_guide(data, new_or_used)


def _result_from_guide(data: Optional[dict], new_or_used: str) -> Optional[ValuationResult]:
    if not data:
        return None
    avg = data.get("qty_avg_price") or data.get("avg_price")
    if avg in (None, "", "0", "0.0000"):
        return None
    try:
        value = Decimal(str(avg))
    except Exception:
        return None
    if value <= 0:
        return None

    def _dec(key):
        raw = data.get(key)
        try:
            d = Decimal(str(raw))
            return d if d > 0 else None
        except Exception:
            return None

    sample = data.get("total_quantity") or data.get("unit_quantity")
    try:
        sample = int(sample) if sample is not None else None
    except Exception:
        sample = None

    cond = "new" if new_or_used == "N" else "used"
    return ValuationResult(
        value=value,
        low=_dec("min_price"),
        high=_dec("max_price"),
        source=ValuationSource.bricklink,
        sample_size=sample,
        notes=f"BrickLink price guide (sold, {cond}); qty-avg of {sample or '?'} lot(s)",
    )
