"""Edge cases of parsing and the HTTP client: odd payloads, network failures, non-JSON."""

from __future__ import annotations

import httpx
import pytest

from volvo_selekt_mcp import server
from volvo_selekt_mcp.client import SelektClient, SelektError, error_detail
from volvo_selekt_mcp.parse import (
    _get,
    _num,
    accessories_list,
    equipment_flags,
    ex30_type,
    mark_duplicates,
    summarize_detail,
    summarize_result,
    wltp_km,
)

# ------------------------------------------------------------------ parse


def test_get_stops_at_non_dict():
    assert _get({"a": "text"}, "a", "b", default="x") == "x"


def test_num_ignores_bools_and_strings():
    assert _num(True) is None and _num("12") is None and _num(3) == 3.0


def test_ex30_between_wltp_bands_is_unknown():
    assert ex30_type("EX30", "Plus", 400, 271)["type"] == "unknown"


def test_wltp_falls_back_to_marketing_feature():
    vehicle = {"Marketing": {"Features": ["junk", {"Label": "Range", "Value": "n/a"}, {"Label": "Battery Range", "Value": "476 km"}]}}
    assert wltp_km(vehicle) == 476.0
    assert wltp_km({"Marketing": {"Features": [{"Label": "Range", "Value": None}]}}) is None


def _car(vin, km=1000, dealer="Vermant A", reg="2024-01-01"):
    return {"id": vin, "vin": vin, "mileage_km": km, "price_eur": 1.0, "first_registration": reg, "colour": None, "dealer": dealer}


def test_duplicates_without_vin_short_vin_or_dealer():
    cars = mark_duplicates([_car(None), _car("SHORT"), _car("SHORT"), _car("YV12ZEL97RS065347", dealer=None),
                            _car("YV12ZEL97RS065340", dealer=None)])
    assert [c["likely_duplicate_of"] for c in cars] == [None, None, "SHORT", None, "YV12ZEL97RS065347"]
    assert "zelfde dealergroep" not in cars[4]["duplicate_signals"]
    assert cars[2]["duplicate_confidence"] == "zeker"


def test_duplicate_with_unknown_registration_and_missing_km():
    a, b = _car("YV12ZEL97RS065347", reg=None), _car("YV12ZEL97RS065340")
    mark_duplicates([a, b])
    assert "inschrijving onbekend" in b["duplicate_signals"]
    c, d = _car("YV12ZEL97RS065347", km=None), _car("YV12ZEL97RS065340")
    mark_duplicates([c, d])
    assert d["likely_duplicate_of"] is None


def _vdp(model="EX40", variant="Plus", standard=None, options=None, features=None, contacts=None, links=None):
    return {
        "Vehicle": {
            "Details": {
                "Hash": "1abcdefghijklmnopqrstuvwxyz5",
                "Physical": {"EquipmentOptions": options or [], "ExternalLinks": links or []},
                "Specification": {"Model": model, "Variant": variant},
                "Marketing": {"Features": features or []},
                "Retailer": {"Contacts": contacts or []},
            },
            "StandardEquipment": standard or [],
        }
    }


def test_detail_merges_options_and_accessories_without_duplicates():
    detail = summarize_detail(
        _vdp(standard=[{"Name": "Warmtepomp"}, "junk", {"Name": ""}],
             options=[{"Name": "Warmtepomp"}, {"Name": "Trekhaak", "IsStandard": False}, {"Description": "Pano dak", "IsStandard": True}]),
        accessories=[{"name": "Trekhaak", "source": "accessories"}, {"name": "Dakkoffer", "source": "accessories"}],
    )
    assert detail["equipment"] == ["Warmtepomp", "Trekhaak", "Pano dak", "Dakkoffer (accessoire)"]
    assert detail["flags"]["tow_hitch"] is True
    assert "ex30_type" not in detail


def test_detail_version_tow_does_not_downgrade_fitted_hitch():
    detail = summarize_detail(_vdp(variant="Plus + trekhaak (accessoire)", standard=[{"Name": "Elektrische trekhaak"}]))
    assert detail["flags"]["tow_hitch"] is True
    assert len(detail["flags"]["evidence"]["tow_hitch"]) == 2


def test_detail_skips_odd_features_contacts_and_links():
    detail = summarize_detail(_vdp(
        features=["junk", {"Label": "x"}, {"DisplayLabel": "Kleur", "DisplayValue": "Blauw"}],
        contacts=["junk", {"Type": "Fax", "Value": "1"}, {"Type": "Telephone", "Value": "+32"}],
        links=["junk", {"Url": "http://insecure"}, {"Url": "https://ok", "Provider": "CarPass", "Type": "Audit"}],
    ))
    assert detail["features"] == {"Kleur": "Blauw"}
    assert detail["dealer_contact"] == {"telephone": "+32"}
    assert detail["links"] == [{"provider": "CarPass", "type": "Audit", "url": "https://ok"}]
    assert detail["warranty"]["programme"] is None


def test_detail_programme_without_text():
    vdp = _vdp()
    vdp["Content"] = {"ApprovedUsedInformation": {"Title": "Voordelen", "Information": {"Fields": {"Values": ["junk", {"Value": ""}]}}}}
    assert summarize_detail(vdp)["warranty"]["programme"] == {"title": "Voordelen", "text": None}


def test_summarize_detail_tolerates_non_dict():
    assert summarize_detail("nope")["model"] is None  # type: ignore[arg-type]


def test_search_result_options_without_tow_hitch():
    raw = {"Vehicle": {"Physical": {"EquipmentOptions": ["junk", {"Name": "Pano dak"}]}, "Specification": {}}}
    assert summarize_result(raw)["tow_hitch_hint"] is None


def test_equipment_flags_with_only_unrelated_items():
    assert equipment_flags([{"name": "Pano dak"}])["tow_hitch"] is False


@pytest.mark.parametrize(
    ("payload", "names"),
    [
        ({"Accessories": [{"Name": "Trekhaak"}]}, ["Trekhaak"]),
        ({"Results": [{"Description": "Dakkoffer"}, "junk", {"Name": ""}]}, ["Dakkoffer"]),
        ({"Items": "not a list", "Other": []}, []),
        ([{"Name": "Fietsdrager"}], ["Fietsdrager"]),
        (None, []),
    ],
)
def test_accessories_list_shapes(payload, names):
    assert [a["name"] for a in accessories_list(payload)] == names


# ------------------------------------------------------------------ client


def make(handler) -> SelektClient:
    client = SelektClient(transport=httpx.MockTransport(handler))
    client.min_interval = 0.0
    return client


def token_then(handler):
    def wrapped(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": "t"})
        return handler(request)

    return wrapped


def test_error_detail_with_json_list_and_empty_messages():
    assert error_detail(httpx.Response(500, json=["x"])) == ""
    assert error_detail(httpx.Response(500, json={"Error": {"Code": "", "UserMessage": "Oops"}})) == "Oops"


async def test_network_error_is_wrapped():
    def boom(request):
        raise httpx.ConnectError("down", request=request)

    client = make(boom)
    with pytest.raises(SelektError, match="Netwerkfout naar Codeweavers: ConnectError"):
        await client.search({})
    await client.aclose()


async def test_token_answer_that_is_not_json():
    client = make(lambda r: httpx.Response(200, text="<html>maintenance</html>"))
    with pytest.raises(SelektError, match="geen JSON.*maintenance"):
        await client.search({})
    await client.aclose()


async def test_token_answer_without_expiry_uses_default_lifetime():
    client = make(lambda r: httpx.Response(200, json={"SessionToken": "s"}))
    session = await client.new_guest_session()
    assert session.token == "s" and session.expires_in_s == 1200.0
    await client.aclose()


async def test_api_answer_that_is_not_json():
    client = make(token_then(lambda r: httpx.Response(200, text="not json")))
    with pytest.raises(SelektError, match="Geen geldige JSON"):
        await client.search({})
    await client.aclose()


async def test_token_is_reused_until_expiry():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": "t", "SessionExpiryDetails": {"ExpiresIn": 1200000}})
        return httpx.Response(200, json={"VehiclesSearched": 1})

    client = make(handler)
    await client.search({})
    await client.search({})
    assert calls.count("/api/guest/initialise/proposal") == 1
    await client.aclose()


async def test_storefront_network_error_and_page_without_reference():
    def site_down(request):
        if request.url.host == "selekt.volvocars.be":
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={})

    client = make(token_then(site_down))
    with pytest.raises(SelektError, match="Storefront laden mislukt: ReadTimeout"):
        await client.refresh_store_reference()
    await client.aclose()

    client = make(token_then(lambda r: httpx.Response(200, text="<html>no meta</html>")))
    with pytest.raises(SelektError, match="Geen store-referentie"):
        await client.refresh_store_reference()
    await client.aclose()


@pytest.mark.parametrize("payload", [["list"], {"VehiclesSearched": 0}, {"VehiclesSearched": 0, "FacetCategories": {}}])
def test_store_unknown_signal_needs_disabled_facets(payload):
    from volvo_selekt_mcp.client import _store_looks_unknown

    assert _store_looks_unknown(payload) is False


async def test_geocode_without_results_and_accessories_errors():
    def handler(request):
        if request.url.path.endswith("/accessories"):
            return httpx.Response(500, json={"Error": {"TechnicalMessage": "boom"}})
        return httpx.Response(200, json={"Results": ["junk"]})

    client = make(token_then(handler))
    assert await client.geocode("x") is None
    assert await client.accessories("r") is None
    await client.aclose()


# ------------------------------------------------------------------ server


def test_client_is_created_lazily(monkeypatch):
    monkeypatch.setattr(server, "_client", None)
    first = server.client()
    assert isinstance(first, SelektClient) and server.client() is first


def test_main_serves_over_stdio(monkeypatch):
    calls = []
    monkeypatch.setattr(server.mcp, "run", lambda transport: calls.append(transport))
    server.main()
    assert calls == ["stdio"]


async def test_search_stops_on_non_object_answer(monkeypatch):
    class Odd:
        async def search(self, body):
            return ["not", "an", "object"]

    monkeypatch.setattr(server, "_client", Odd())
    result = await server.search_cars(fuel="any")
    assert result["returned"] == 0 and result["total_matching_api"] is None
