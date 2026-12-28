"""Live contract tests against the real Codeweavers API.

Run with:  uv run pytest -m live
They are skipped by default (see pyproject addopts). All requests go through
the client's throttle (>= 1 s apart); a full run takes about 15 s.

The point is to notice when Codeweavers changes something the server depends
on: the guest-token flow, or a search facet that silently stops filtering.
"""

from __future__ import annotations

import datetime as dt

import pytest
import pytest_asyncio

from volvo_selekt_mcp import server
from volvo_selekt_mcp.client import SelektClient

pytestmark = [pytest.mark.live, pytest.mark.asyncio(loop_scope="module")]

BERLAAR = {"latitude": 51.12, "longitude": 4.66}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def baseline() -> int:
    """Total stock of the Belgian store, all fuels, no filters."""
    result = await server.search_cars(fuel="any", max_results=1)
    total = result["total_matching_api"]
    assert isinstance(total, int) and total > 50, f"implausible baseline stock: {total}"
    return total


async def test_guest_token_flow():
    client = SelektClient()
    try:
        session = await client.new_guest_session()
    finally:
        await client.aclose()
    assert len(session.token) >= 16
    assert 60 <= session.expires_in_s <= 24 * 3600, session.expires_in_s


async def total(**filters) -> tuple[int, list[dict]]:
    result = await server.search_cars(max_results=100, **filters)
    return result["total_matching_api"], result["cars"]


def assert_narrows(name: str, count: int, base: int) -> None:
    assert 0 < count < base, f"facet {name} did not narrow results ({count} of {base}); renamed or ignored by the API?"


async def test_fuel_facet(baseline):
    count, cars = await total(fuel="electric")
    assert_narrows("Fuel", count, baseline)
    assert all(c["fuel"] == "Electric" for c in cars)


async def test_models_facet(baseline):
    count, cars = await total(fuel="any", model="EX30")
    assert_narrows("Models", count, baseline)
    assert all(c["model"] == "EX30" for c in cars)


async def test_price_below_facet(baseline):
    count, _ = await total(fuel="any", price_max=30000)
    assert_narrows("OnTheRoadPriceBelow", count, baseline)


async def test_price_above_facet(baseline):
    count, _ = await total(fuel="any", price_min=60000)
    assert_narrows("OnTheRoadPriceAbove", count, baseline)


async def test_registration_year_facet(baseline):
    count, _ = await total(fuel="any", year_min=dt.date.today().year - 1)
    assert_narrows("RegistrationYearAbove", count, baseline)


async def test_mileage_facet(baseline):
    count, _ = await total(fuel="any", km_max=10000)
    assert_narrows("MileagesBelow", count, baseline)


async def test_location_radius_and_distance(baseline):
    count, cars = await total(fuel="any", radius_km=30, **BERLAAR)
    assert_narrows("Location.Distance", count, baseline)
    assert cars and all(c["distance_km"] is not None and c["distance_km"] <= 30 for c in cars)
    distances = [c["distance_km"] for c in cars]
    assert distances == sorted(distances), "results are no longer sorted by distance"


async def test_postcode_geocoding():
    result = await server.search_cars(postcode="2590", radius_km=5, max_results=1)
    loc = result["location"]
    assert loc and abs(loc["latitude"] - 51.10) < 0.1 and abs(loc["longitude"] - 4.66) < 0.1


async def test_store_reference_recovers_from_storefront():
    """Loads selekt.volvocars.be once (the site is rate limited, so only here)."""
    client = SelektClient()
    client.store_reference = "00000000-0000-0000-0000-000000000000"
    try:
        data = await client.search({"Page": 1, "ResultsPerPage": 1, "Filters": {"Vehicle": {"SelectedFacets": {}}}})
    finally:
        await client.aclose()
    assert client.store_reference == "9534a40d-78b1-402b-9db5-49ffb321b868"
    assert data["TotalResults"] > 50
