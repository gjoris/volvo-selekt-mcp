"""Step definitions for the Gherkin scenarios in tests/features/."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from fake_codeweavers import STOCK, FakeCodeweavers
from volvo_selekt_mcp import server

scenarios("features/search_cars.feature", "features/get_car.feature")


@pytest.fixture
def ctx() -> dict[str, Any]:
    return {}


def run(ctx: dict, tool, **kwargs) -> None:
    """Call a tool on a fresh client bound to this event loop; store result or error."""

    async def call():
        server._client = ctx["api"].client()
        try:
            return await tool(**kwargs)
        finally:
            await server._client.aclose()
            server._client = None

    try:
        ctx["result"] = asyncio.run(call())
        ctx["error"] = None
    except ValueError as exc:
        ctx["result"], ctx["error"] = None, str(exc)


def cars(ctx) -> list[dict]:
    return ctx["result"]["cars"]


def by_vin(ctx, vin: str) -> dict:
    return next(c for c in cars(ctx) if c["vin"] == vin)


def stock(vin: str):
    return next(c for c in STOCK if c.vin == vin)


# ------------------------------------------------------------------ given


@given("the Volvo Selekt API with the test stock", target_fixture="ctx")
def api(ctx, monkeypatch):
    ctx["api"] = FakeCodeweavers()
    ctx["monkeypatch"] = monkeypatch
    return ctx


@given(parsers.parse('the API ignores the "{facet}" filter'))
def ignores(ctx, facet):
    ctx["api"].ignore_facets.add(facet)


@given(parsers.parse("the API returns {size:d} cars per page"))
def page_size(ctx, size):
    ctx["monkeypatch"].setattr(server, "PAGE_SIZE", size)


# ------------------------------------------------------------------ when: search


@when(parsers.parse("I search electric cars within {radius:d} km of latitude {lat:f} and longitude {lon:f}"))
def search_radius(ctx, radius, lat, lon):
    run(ctx, server.search_cars, latitude=lat, longitude=lon, radius_km=radius)


@when(parsers.re(r'I search model "(?P<model>[^"]+)" within (?P<radius>\d+) km of latitude (?P<lat>[\d.]+) and longitude (?P<lon>[\d.]+)(?P<hide> hiding duplicates)?$'))
def search_model_radius(ctx, model, radius, lat, lon, hide):
    run(ctx, server.search_cars, model=model, latitude=float(lat), longitude=float(lon), radius_km=int(radius),
        hide_duplicates=bool(hide))


@when(parsers.parse('I search electric cars within {radius:d} km of postcode "{postcode}"'))
def search_postcode(ctx, radius, postcode):
    run(ctx, server.search_cars, postcode=postcode, radius_km=radius)


@when(parsers.parse("I search electric cars with price between {low:d} and {high:d}, at most {km:d} km and registered from {year:d}"))
def search_filters(ctx, low, high, km, year):
    run(ctx, server.search_cars, price_min=low, price_max=high, km_max=km, year_min=year)


BOUNDS = {
    r"at most (?P<v>\d+) km": ("km_max", {}),
    r"a price of at most (?P<v>\d+)": ("price_max", {}),
    r"a price of at least (?P<v>\d+)": ("price_min", {}),
    r"a registration from (?P<v>\d+)": ("year_min", {}),
    r"a radius of (?P<v>\d+) km": ("radius_km", {"latitude": 51.12, "longitude": 4.66}),
}


@when(parsers.re(r"I search electric cars with (?P<bound>(at most \d+ km|a price of at (most|least) \d+|a registration from \d+|a radius of \d+ km))$"))
def search_bound(ctx, bound):
    import re

    for pattern, (arg, extra) in BOUNDS.items():
        match = re.fullmatch(pattern, bound)
        if match:
            run(ctx, server.search_cars, **{arg: int(match.group("v"))}, **extra)
            return
    raise AssertionError(f"no step mapping for {bound!r}")


@when(parsers.re(r"I search all fuels without a location(, at most (?P<limit>\d+) results)?$"))
def search_all(ctx, limit):
    run(ctx, server.search_cars, fuel="any", **({"max_results": int(limit)} if limit else {}))


@when(parsers.parse('I search all fuels without a location sorted by "{sort}"'))
def search_sorted(ctx, sort):
    run(ctx, server.search_cars, fuel="any", sort=sort)


@when(parsers.re(r'I search model "(?P<model>[^"]+)" without a location(?P<noreserved>, leaving out reserved cars)?$'))
def search_model(ctx, model, noreserved):
    run(ctx, server.search_cars, model=model, fuel="any", include_reserved=not noreserved)


@when(parsers.parse("I search with only a latitude"))
def search_only_lat(ctx):
    run(ctx, server.search_cars, latitude=51.12)


@when(parsers.parse("I search with a radius but no location"))
def search_radius_only(ctx):
    run(ctx, server.search_cars, radius_km=10)


@when(parsers.parse('I search with the unknown postcode "{postcode}"'))
def search_unknown_postcode(ctx, postcode):
    run(ctx, server.search_cars, postcode=postcode)


# ------------------------------------------------------------------ when: get_car


@when(parsers.re(r'I ask for the car with VIN "(?P<vin>[^"]+)" by its (?P<how>ad URL|id|reference)(?P<noacc> without accessories)?$'))
def ask_car(ctx, vin, how, noacc):
    car = stock(vin)
    car_id = {"ad URL": f"https://selekt.volvocars.be/nl-BE/store/all/vehicles/{car.hash}", "id": car.hash,
              "reference": car.reference}[how]
    run(ctx, server.get_car, car_id=f"  {car_id} ", include_accessories=not noacc)


@when(parsers.parse('I ask for the car "{car_id}"'))
def ask_raw(ctx, car_id):
    run(ctx, server.get_car, car_id=car_id)


# ------------------------------------------------------------------ then: search


@then(parsers.parse("I get {count:d} cars"))
def count_cars(ctx, count):
    assert ctx["error"] is None, ctx["error"]
    assert ctx["result"]["returned"] == count == len(cars(ctx))


@then("the cars are sorted by distance")
def sorted_distance(ctx):
    distances = [c["distance_km"] for c in cars(ctx)]
    assert distances == sorted(distances)


@then("the cars are sorted by price")
def sorted_price(ctx):
    prices = [c["price_eur"] for c in cars(ctx)]
    assert prices == sorted(prices)


@then(parsers.parse('the cars are sorted by "{field}" "{direction}"'))
def sorted_field(ctx, field, direction):
    values = [c[field] for c in cars(ctx)]
    assert values == sorted(values, reverse=direction == "descending")


@then(parsers.parse("every car has a distance of at most {radius:d} km"))
def within(ctx, radius):
    assert all(c["distance_km"] <= radius for c in cars(ctx))


@then(parsers.parse('the first car is at "{dealer}" in "{town}"'))
def first_car(ctx, dealer, town):
    assert (cars(ctx)[0]["dealer"], cars(ctx)[0]["town"]) == (dealer, town)


@then("the first car has an ad URL on selekt.volvocars.be")
def ad_url(ctx):
    assert cars(ctx)[0]["url"] == f"https://selekt.volvocars.be/nl-BE/store/all/vehicles/{cars(ctx)[0]['id']}"


@then(parsers.parse('the car with VIN "{vin}" is an EX30 "{kind}" based on "{basis}"'))
def ex30(ctx, vin, kind, basis):
    car = by_vin(ctx, vin)
    assert (car["ex30_type"]["type"], car["ex30_type"]["basis"]) == (kind, basis)


@then(parsers.parse('the car with VIN "{dup}" is a duplicate of the car with VIN "{orig}" with confidence "{confidence}"'))
def duplicate(ctx, dup, orig, confidence):
    car = by_vin(ctx, dup)
    assert car["likely_duplicate_of"] == by_vin(ctx, orig)["id"]
    assert car["duplicate_confidence"] == confidence


@then(parsers.parse("the result reports {count:d} likely duplicate"))
def dup_count(ctx, count):
    assert ctx["result"]["likely_duplicates"] == count


@then(parsers.parse('no car has VIN "{vin}"'))
def no_vin(ctx, vin):
    assert all(c["vin"] != vin for c in cars(ctx))


@then(parsers.parse('the location is resolved to "{place}"'))
def resolved(ctx, place):
    assert ctx["result"]["location"]["resolved"] == place


@then(parsers.parse("every car costs between {low:d} and {high:d} euro"))
def prices(ctx, low, high):
    assert cars(ctx) and all(low <= c["price_eur"] <= high for c in cars(ctx))


@then(parsers.parse("every car has at most {km:d} km"))
def mileage(ctx, km):
    assert cars(ctx) and all(c["mileage_km"] <= km for c in cars(ctx))


@then(parsers.parse("every car has a price of at most {price:d}"))
def price_max(ctx, price):
    assert cars(ctx) and all(c["price_eur"] <= price for c in cars(ctx))


@then(parsers.parse("every car has a price of at least {price:d}"))
def price_min(ctx, price):
    assert cars(ctx) and all(c["price_eur"] >= price for c in cars(ctx))


@then(parsers.parse("every car has a registration from {year:d}"))
def registration_from(ctx, year):
    assert cars(ctx) and all(int(c["first_registration"][:4]) >= year for c in cars(ctx))


@then(parsers.parse("every car was first registered in {year:d} or later"))
def registered(ctx, year):
    assert all(int(c["first_registration"][:4]) >= year for c in cars(ctx))


@then("the API reported more matches than were returned")
def more_matches(ctx):
    assert ctx["result"]["total_matching_api"] > ctx["result"]["returned"]


@then(parsers.parse("the API reported {count:d} matches"))
def api_matches(ctx, count):
    assert ctx["result"]["total_matching_api"] == count


@then("no car has a distance")
def no_distance(ctx):
    assert all(c["distance_km"] is None for c in cars(ctx))


@then("the result has no location")
def no_location(ctx):
    assert ctx["result"]["location"] is None


@then(parsers.parse("the API was asked for {pages:d} pages"))
def pages_asked(ctx, pages):
    assert [s["Page"] for s in ctx["api"].searches] == list(range(1, pages + 1))


@then("no car is reserved")
def none_reserved(ctx):
    assert cars(ctx) and not any(c["reserved"] for c in cars(ctx))


@then(parsers.parse('the search fails with "{message}"'))
@then(parsers.parse('the request fails with "{message}"'))
def fails(ctx, message):
    assert ctx["error"] and message in ctx["error"]


# ------------------------------------------------------------------ then: get_car

FLAG = {"true": True, "false": False, "unknown": None}


@then(parsers.parse('the {name} flag is "{value}"'))
def flag(ctx, name, value):
    key = {"heat pump": "heat_pump", "360° camera": "camera_360", "tow hitch": "tow_hitch"}[name]
    assert ctx["result"]["flags"][key] == FLAG.get(value, value)


@then(parsers.re(r"dealer accessories were (?P<neg>not )?available"))
def accessories(ctx, neg):
    assert ctx["result"]["accessories_available"] is (not neg)


@then(parsers.parse('the dealer e-mail is "{email}"'))
def email(ctx, email):
    assert ctx["result"]["dealer_contact"]["email"] == email


@then(parsers.parse('the warranty text mentions "{text}"'))
def warranty(ctx, text):
    assert text in ctx["result"]["warranty"]["programme"]["text"]


@then(parsers.parse("the WLTP range is {wltp:d} km and the city range is {city:d} km"))
def ranges(ctx, wltp, city):
    assert (ctx["result"]["wltp_km"], ctx["result"]["wltp_city_km"]) == (wltp, city)


@then(parsers.parse('the car model is "{model}"'))
def model(ctx, model):
    assert ctx["result"]["model"] == model


@then(parsers.parse('the car is reserved since "{date}"'))
def reserved_since(ctx, date):
    assert ctx["result"]["reserved"] is True and ctx["result"]["reserved_date"] == date
