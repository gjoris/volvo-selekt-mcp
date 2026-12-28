import time

import httpx
import pytest

from volvo_selekt_mcp.client import SelektClient, SelektError


def make_client(handler):
    return SelektClient(min_interval=1.0, transport=httpx.MockTransport(handler))


async def test_token_is_fetched_and_refreshed_on_401():
    calls = []
    tokens = iter(["tok1", "tok2"])

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.headers.get("X-CW-CustomerToken")))
        assert request.headers["X-CW-DigitalRetailStoreReference"]
        if request.url.path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": next(tokens), "SessionExpiryDetails": {"ExpiresIn": 1200000}})
        if request.headers.get("X-CW-CustomerToken") == "tok1":
            return httpx.Response(401, json={"Error": {"TechnicalMessage": "expired"}})
        return httpx.Response(200, json={"Results": [], "TotalResults": 0})

    client = make_client(handler)
    client.min_interval = 0.0  # keep the test fast; the real floor is enforced in __init__
    data = await client.search({"Filters": {}})
    assert data["TotalResults"] == 0
    assert [c[0] for c in calls].count("/api/guest/initialise/proposal") == 2
    assert calls[-1][1] == "tok2"
    await client.aclose()


def test_min_interval_floor():
    assert SelektClient(min_interval=0.1).min_interval == 1.0


async def test_throttle_spaces_requests():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": "t"})
        return httpx.Response(200, json={})

    client = make_client(handler)
    start = time.monotonic()
    await client.search({})
    await client.search({})
    assert time.monotonic() - start >= 2.0  # token + 2 searches => 2 gaps of >= 1 s
    await client.aclose()


async def test_errors_and_404():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": "t"})
        if "by-reference" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(500, json={"Error": {"TechnicalMessage": "boom"}})

    client = make_client(handler)
    client.min_interval = 0.0
    assert await client.vehicle_by_reference("x") is None
    with pytest.raises(SelektError, match="boom"):
        await client.search({})
    await client.aclose()


async def test_missing_token_raises():
    client = make_client(lambda r: httpx.Response(200, json={"UserToken": ""}))
    client.min_interval = 0.0
    with pytest.raises(SelektError, match="token"):
        await client.search({})
    await client.aclose()


async def test_token_failure_names_status_and_codeweavers_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"Error": {"UserMessage": "Not allowed", "TechnicalMessage": "ApiKey required", "Code": "11020"}},
        )

    client = make_client(handler)
    client.min_interval = 0.0
    with pytest.raises(SelektError) as info:
        await client.search({})
    message = str(info.value)
    assert "HTTP 401" in message and "11020" in message and "ApiKey required" in message
    assert "README" in message
    await client.aclose()


async def test_token_failure_reports_plutus_style_errors_and_plain_bodies():
    def plutus(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"UserToken": "", "HasError": True,
                                         "Errors": [{"TechnicalMessage": "No credentials provided", "Code": "110016"}]})

    client = make_client(plutus)
    client.min_interval = 0.0
    with pytest.raises(SelektError, match="110016.*No credentials provided"):
        await client.search({})
    await client.aclose()

    client = make_client(lambda r: httpx.Response(429, text="079c69a5-38d3-43fb-b986-c0e06cc5bb44"))
    client.min_interval = 0.0
    with pytest.raises(SelektError, match="HTTP 429.*079c69a5"):
        await client.search({})
    await client.aclose()


async def test_new_guest_session_returns_token_and_lifetime():
    client = make_client(lambda r: httpx.Response(200, json={"UserToken": "t", "SessionExpiryDetails": {"ExpiresIn": 1200000}}))
    client.min_interval = 0.0
    session = await client.new_guest_session()
    assert session.token == "t" and session.expires_in_s == 1200.0
    await client.aclose()


def _store_aware_handler(pages: list[str], site_status: int = 200):
    import pathlib

    fixture = (pathlib.Path(__file__).parent / "fixtures" / "storefront.html").read_text()
    good = "11111111-2222-4333-8444-555555555555"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "selekt.volvocars.be":
            pages.append(str(request.url))
            assert "X-CW-CustomerToken" not in request.headers
            return httpx.Response(site_status, text=fixture if site_status == 200 else "079c69a5")
        if request.url.path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": "t"})
        if request.headers["X-CW-DigitalRetailStoreReference"] == good:
            return httpx.Response(200, json={"TotalResults": 5, "VehiclesSearched": 900,
                                             "FacetCategories": {"Fuel": {"Enabled": True}}, "Results": []})
        return httpx.Response(200, json={"TotalResults": 0, "VehiclesSearched": 0,
                                         "FacetCategories": {"Fuel": {"Enabled": False}, "Model": {"Enabled": False}}})

    return handler


async def test_unknown_store_reference_is_refreshed_from_site_once():
    pages: list[str] = []
    client = make_client(_store_aware_handler(pages))
    client.min_interval = 0.0
    client.store_reference = "00000000-0000-0000-0000-000000000000"
    data = await client.search({})
    assert data["TotalResults"] == 5
    assert client.store_reference == "11111111-2222-4333-8444-555555555555"
    assert pages == ["https://selekt.volvocars.be/nl-BE/store/"]

    client.store_reference = "00000000-0000-0000-0000-000000000000"
    with pytest.raises(SelektError, match="store-referentie"):
        await client.search({})
    assert len(pages) == 1  # the website is rate limited: load it at most once per process
    await client.aclose()


async def test_store_refresh_reports_site_errors():
    client = make_client(_store_aware_handler([], site_status=429))
    client.min_interval = 0.0
    client.store_reference = "00000000-0000-0000-0000-000000000000"
    with pytest.raises(SelektError, match="HTTP 429"):
        await client.search({})
    await client.aclose()


async def test_valid_store_with_zero_results_is_not_refreshed():
    pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "selekt.volvocars.be":
            pages.append(str(request.url))
        if request.url.path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": "t"})
        return httpx.Response(200, json={"TotalResults": 0, "VehiclesSearched": 927,
                                         "FacetCategories": {"Fuel": {"Enabled": True}}})

    client = make_client(handler)
    client.min_interval = 0.0
    assert (await client.search({}))["TotalResults"] == 0
    assert pages == []
    await client.aclose()


async def test_vehicle_details_page_uses_current_store_reference():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": "t"})
        seen.append(request.url.path)
        return httpx.Response(200, json={})

    client = make_client(handler)
    client.min_interval = 0.0
    client.store_reference = "abc"
    await client.vehicle_details_page("HASH")
    assert seen == ["/api/digital-retail-store/abc/vehicle-details-page/HASH"]
    await client.aclose()
