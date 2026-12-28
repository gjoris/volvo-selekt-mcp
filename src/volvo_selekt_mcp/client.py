"""HTTP client for the Codeweavers API behind selekt.volvocars.be.

* Guest token: POST /api/guest/initialise/proposal with {"ApiKey": null}
  returns a UserToken valid for ~20 minutes. It is sent as X-CW-CustomerToken.
  We refresh it a minute before expiry and once more on any 401.
* Every request carries X-CW-DigitalRetailStoreReference, the id of the
  Belgian Volvo Selekt store (read from the page's cw-application-configuration
  meta tag on 2026-12-28).
* All requests share one throttle: at least ``min_interval`` seconds apart.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from typing import Any

import httpx

from .parse import store_reference_from_html

API_BASE = "https://services.codeweavers.net"
STORE_REFERENCE = os.environ.get("VOLVO_SELEKT_STORE_REFERENCE", "9534a40d-78b1-402b-9db5-49ffb321b868")
ORIGIN = "https://selekt.volvocars.be"
STOREFRONT_URL = ORIGIN + "/nl-BE/store/"
USER_AGENT = "Mozilla/5.0 (compatible; volvo-selekt-mcp/0.1; read-only)"


TOKEN_HINT = "Mogelijk is de guest-tokenflow van Codeweavers gewijzigd; zie README, 'Fragile parts'."


class SelektError(RuntimeError):
    pass


def _store_looks_unknown(data: Any) -> bool:
    """True for the empty answer the API gives to an unknown store reference."""
    if not isinstance(data, dict) or data.get("VehiclesSearched"):
        return False
    facets = data.get("FacetCategories")
    if not isinstance(facets, dict) or not facets:
        return False
    return not any(isinstance(f, dict) and f.get("Enabled") for f in facets.values())


@dataclass(frozen=True)
class GuestSession:
    token: str
    expires_in_s: float


def error_detail(resp: httpx.Response) -> str:
    """Short, untrusted-safe description of a Codeweavers error response.

    Handles the API style ({"Error": {...}}), the Plutus login style
    ({"Errors": [...]}) and plain-text bodies such as CloudFront's 429 request id.
    """
    try:
        data = resp.json()
    except ValueError:
        text = resp.text.strip().replace("\n", " ")
        return text[:200]
    errors: list[Any] = []
    if isinstance(data, dict):
        if isinstance(data.get("Error"), dict):
            errors.append(data["Error"])
        if isinstance(data.get("Errors"), list):
            errors.extend(e for e in data["Errors"] if isinstance(e, dict))
    parts = []
    for err in errors[:3]:
        code = str(err.get("Code") or "").strip()
        msg = str(err.get("TechnicalMessage") or err.get("UserMessage") or "").strip()
        parts.append(f"code {code}: {msg}" if code else msg)
    return "; ".join(p for p in parts if p)[:300]


class SelektClient:
    def __init__(self, min_interval: float | None = None, timeout: float = 30.0, transport: Any = None) -> None:
        interval = float(os.environ.get("VOLVO_SELEKT_MIN_INTERVAL", "1.2")) if min_interval is None else min_interval
        self.min_interval = max(1.0, interval)
        self._http = httpx.AsyncClient(
            base_url=API_BASE,
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": USER_AGENT},
        )
        self.store_reference = STORE_REFERENCE
        self._site_loaded = False
        self._token: str | None = None
        self._token_expires = 0.0
        self._last_request = 0.0
        self._throttle_lock = asyncio.Lock()
        self._token_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _throttle(self) -> None:
        async with self._throttle_lock:
            wait = self._last_request + self.min_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request = time.monotonic()

    def _api_headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "Origin": ORIGIN,
            "Referer": ORIGIN + "/",
            "X-CW-DigitalRetailStoreReference": self.store_reference,
            "X-CW-ApplicationName": "Storefront",
            "X-CW-Accept-Language": "nl-BE",
        }
        headers.update(extra or {})
        return headers

    async def _send(self, method: str, path: str, headers: dict[str, str] | None = None, **kwargs: Any) -> httpx.Response:
        await self._throttle()
        try:
            return await self._http.request(method, path, headers=self._api_headers(headers), **kwargs)
        except httpx.HTTPError as exc:
            raise SelektError(f"Netwerkfout naar Codeweavers: {exc.__class__.__name__}") from exc

    async def new_guest_session(self) -> GuestSession:
        """Ask Codeweavers for a fresh anonymous guest token."""
        resp = await self._send("POST", "/api/guest/initialise/proposal", json={"ApiKey": None})
        detail = error_detail(resp)
        if resp.status_code != 200:
            raise SelektError(f"Guest token ophalen mislukt (HTTP {resp.status_code}; {detail or 'geen details'}). {TOKEN_HINT}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise SelektError(f"Guest token: geen JSON (HTTP 200; {detail}). {TOKEN_HINT}") from exc
        token = (data.get("UserToken") or data.get("SessionToken")) if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise SelektError(f"Guest token ontbreekt in antwoord ({detail or 'geen details'}). {TOKEN_HINT}")
        expires_ms = (data.get("SessionExpiryDetails") or {}).get("ExpiresIn")
        lifetime = expires_ms / 1000 if isinstance(expires_ms, (int, float)) and expires_ms > 0 else 1200.0
        return GuestSession(token=token, expires_in_s=float(lifetime))

    async def _ensure_token(self, force: bool = False) -> str:
        async with self._token_lock:
            if not force and self._token and time.monotonic() < self._token_expires:
                return self._token
            session = await self.new_guest_session()
            self._token = session.token
            self._token_expires = time.monotonic() + max(30.0, session.expires_in_s - 60)
            return session.token

    async def request(self, method: str, path: str, *, allow_404: bool = False, **kwargs: Any) -> Any:
        token = await self._ensure_token()
        for attempt in range(2):
            headers = {"X-CW-CustomerToken": token}
            resp = await self._send(method, path, headers=headers, **kwargs)
            if resp.status_code == 401 and attempt == 0:
                token = await self._ensure_token(force=True)
                continue
            if resp.status_code == 404 and allow_404:
                return None
            if resp.status_code >= 400:
                raise SelektError(f"HTTP {resp.status_code} op {path}: {error_detail(resp)}".strip())
            try:
                return resp.json()
            except ValueError as exc:
                raise SelektError(f"Geen geldige JSON van {path}") from exc
        raise SelektError("Authenticatie bleef mislukken")

    # ------------------------------------------------------------------ API calls

    async def search(self, body: dict) -> dict:
        data = await self.request("POST", "/api/vehicles/search-with-facets", json=body)
        if _store_looks_unknown(data):
            await self.refresh_store_reference()
            data = await self.request("POST", "/api/vehicles/search-with-facets", json=body)
        return data

    async def refresh_store_reference(self) -> str:
        """Re-read the store reference from the storefront page.

        The API does not reject an unknown store reference: it returns an
        empty result with every facet disabled. Then the reference in the
        page's cw-application-configuration meta tag is the source of truth.
        The website is behind a CloudFront rate limit, so it is loaded at
        most once per process.
        """
        if self._site_loaded:
            raise SelektError(
                f"De store-referentie {self.store_reference} geeft geen stock, en de site is al eens herladen. "
                "Zet VOLVO_SELEKT_STORE_REFERENCE of zie README, 'Fragile parts'."
            )
        self._site_loaded = True
        await self._throttle()
        try:
            resp = await self._http.get(STOREFRONT_URL, headers={"Accept": "text/html"})
        except httpx.HTTPError as exc:
            raise SelektError(f"Storefront laden mislukt: {exc.__class__.__name__}") from exc
        if resp.status_code != 200:
            raise SelektError(f"Storefront laden mislukt (HTTP {resp.status_code}; {error_detail(resp)})")
        reference = store_reference_from_html(resp.text)
        if not reference:
            raise SelektError("Geen store-referentie gevonden in de storefront-pagina")
        self.store_reference = reference
        return reference

    async def geocode(self, query: str) -> dict | None:
        data = await self.request("POST", "/api/addresses/geolocation/search", json={"AddressDescription": query})
        results = data.get("Results") if isinstance(data, dict) else None
        if results and isinstance(results[0], dict):
            return results[0]
        return None

    async def vehicle_details_page(self, vehicle_hash: str) -> dict | None:
        return await self.request(
            "GET", f"/api/digital-retail-store/{self.store_reference}/vehicle-details-page/{vehicle_hash}", allow_404=True
        )

    async def vehicle_by_reference(self, reference: str) -> dict | None:
        return await self.request("GET", f"/api/vehicles/by-reference/{reference}", allow_404=True)

    async def accessories(self, reference: str) -> Any:
        try:
            return await self.request("GET", f"/api/vehicles/by-reference/{reference}/accessories", allow_404=True)
        except SelektError:
            return None
