from volvo_selekt_mcp.parse import (
    equipment_flags,
    ex30_type,
    html_to_text,
    mark_duplicates,
    summarize_detail,
    summarize_result,
    vehicle_url,
)


def result(vin="YV12ZEL97RS065347", model="EX30", variant="Plus Extended Range", wltp=475.0, hp=271, dealer="Vermant"):
    return {
        "Vehicle": {
            "Hash": "1abcDEF123abcDEF123abc=5",
            "Reference": "a4f7ca68-da3f-4c8c-bb9c-82a6a5ec9474",
            "Physical": {
                "Vin": vin,
                "OnTheRoadPrice": 31990.0,
                "Mileage": 43432,
                "IsReserved": False,
                "Registration": {"DateRegisteredWithDvla": "2024-05-13T00:00:00Z"},
                "EnvironmentalData": {"Battery": {"RangeConsumption": {"Combined": wltp}, "Health": {"Percentage": 99.0}}},
            },
            "Specification": {"Model": model, "Variant": variant, "BrakeHorsePower": hp, "FuelType": "Electric"},
        },
        "Retailer": {"Name": dealer, "Address": {"TownCity": "Mechelen", "Postcode": "2800"}},
        "DistanceFromLocation": {"Value": 16.2},
    }


def test_ex30_type_from_text():
    assert ex30_type("EX30", "Ultra Twin Motor(4x4) Performance", None, None)["type"] == "twin_motor"
    assert ex30_type("EX30", "Single Motor Extended Range Plus", None, None)["type"] == "extended_range"
    assert ex30_type("EX30", "Ultra Single Motor Ext. Range", None, None)["type"] == "extended_range"
    assert ex30_type("EX30", "SRSM", None, None)["type"] == "single_motor"
    assert ex30_type("EX30", "CC Cross Country Ultra AWD", None, None)["type"] == "twin_motor"


def test_ex30_type_from_wltp_and_power():
    assert ex30_type("EX30", "Plus", 337, 271) == {**ex30_type("EX30", "Plus", 337, 271), "type": "single_motor", "basis": "WLTP"}
    assert ex30_type("EX30", "Plus", 476, 271)["type"] == "extended_range"
    assert ex30_type("EX30", "Plus", None, 428)["basis"] == "vermogen"
    assert ex30_type("EX30", "Plus", None, None)["type"] == "unknown"
    assert ex30_type("EX40", "Plus", 476, 271) is None


def test_summarize_result():
    car = summarize_result(result())
    assert car["model"] == "EX30"
    assert car["price_eur"] == 31990.0
    assert car["first_registration"] == "2024-05-13"
    assert car["wltp_km"] == 475
    assert car["town"] == "Mechelen"
    assert car["distance_km"] == 16.2
    assert car["ex30_type"]["type"] == "extended_range"
    assert car["url"].startswith("https://selekt.volvocars.be/nl-BE/store/all/vehicles/")


def test_summarize_result_tolerates_garbage():
    car = summarize_result({"Vehicle": "nope", "Retailer": None})
    assert car["model"] is None and car["url"] is None


def test_vehicle_url_rejects_odd_ids():
    assert vehicle_url("../../evil") is None
    assert vehicle_url("abc def") is None


def test_mark_duplicates():
    a = summarize_result(result(vin="YV12ZEM19T2612974", dealer="Vermant Antwerpen"))
    b = summarize_result(result(vin="YV12ZEM19T2612970", dealer="Vermant Antwerpen Zuid"))
    c = summarize_result(result(vin="YV12ZEM19T2612971", dealer="Elders"))
    c["mileage_km"] = 99
    cars = mark_duplicates([a, b, c])
    assert cars[0]["likely_duplicate_of"] is None
    assert cars[1]["likely_duplicate_of"] == a["id"]
    assert "laatste teken" in cars[1]["duplicate_reason"]
    assert cars[2]["likely_duplicate_of"] is None


def test_mark_duplicates_same_vin():
    a = summarize_result(result())
    b = summarize_result(result())
    b["mileage_km"] = 1
    mark_duplicates([a, b])
    assert "zelfde VIN" in b["duplicate_reason"]


def test_equipment_flags():
    flags = equipment_flags(
        [
            {"name": "Warmtepomp", "source": "standard"},
            {"name": "360°-camera met 3D-weergave", "source": "standard"},
            {"name": "Elektrisch inklapbare trekhaak", "source": "options"},
        ]
    )
    assert flags["heat_pump"] is True and flags["camera_360"] is True and flags["tow_hitch"] is True


def test_equipment_flags_accessory_and_unknown():
    assert equipment_flags([{"name": "Trekhaak (accessoire)", "source": "options"}])["tow_hitch"] == "als accessoire"
    assert equipment_flags([{"name": "Towbar", "source": "accessories"}])["tow_hitch"] == "als accessoire"
    assert equipment_flags([{"name": "360 graden velgen", "source": "standard"}])["camera_360"] is False
    assert equipment_flags([])["heat_pump"] is None


def test_html_to_text_strips_markup_and_scripts_stay_text():
    text = html_to_text('<ol><li><b>Tot 2 jaar\n garantie</b> &#8211; ok</li><li><script>alert(1)</script>x</li></ol>')
    assert "Tot 2 jaar garantie – ok" in text
    assert "<" not in text
    assert html_to_text(None) is None


def test_summarize_detail():
    base = result()
    vdp = {
        "Vehicle": {
            "Details": {**base["Vehicle"], "Retailer": {"Name": "Vermant", "Contacts": [{"Type": "Email", "Value": "x@y.be"}]}},
            "EnvironmentalData": {"Battery": {"RangeConsumption": {"Combined": 476.0, "City": 590.0}}},
            "StandardEquipment": [{"Name": "Warmtepomp"}],
        },
        "Content": {
            "ApprovedUsedInformation": {
                "Title": "Voordelen",
                "Information": {"Fields": {"Values": [{"Value": "<li>Tot 2 jaar garantie</li>"}]}},
            }
        },
    }
    detail = summarize_detail(vdp, [{"name": "Trekhaak", "source": "accessories"}])
    assert detail["wltp_km"] == 476 and detail["wltp_city_km"] == 590
    assert detail["flags"]["heat_pump"] is True
    assert detail["flags"]["tow_hitch"] == "als accessoire"
    assert "Trekhaak (accessoire)" in detail["equipment"]
    assert detail["dealer_contact"] == {"email": "x@y.be"}
    assert "garantie" in detail["warranty"]["programme"]["text"]
    assert "distance_km" not in detail


def test_tow_hitch_factory_wins_over_accessory_and_preparation():
    from volvo_selekt_mcp.parse import equipment_flags as flags

    assert flags([{"name": "Trekhaak met halfautomatische wegklapfunctie (als accessoire)", "source": "options"},
                  {"name": "Volledig elektrische inklapbare trekhaak", "source": "options"}])["tow_hitch"] is True
    assert flags([{"name": "Trekhaak achteraf gemonteerd", "source": "options"}])["tow_hitch"] == "als accessoire"
    assert flags([{"name": "Voorbereiding voor montage trekhaak in accessoire", "source": "options"}])["tow_hitch"] == "voorbereiding"
    assert flags([{"name": "Crochet d’attelage électrique pliable", "source": "options"}])["tow_hitch"] is True


def test_tow_hitch_from_version_text():
    from volvo_selekt_mcp.parse import tow_hitch_from_text

    assert tow_hitch_from_text("Ultra Twin Motor ( 4x4 ) 6 PL + LUCHTVERING/B&W/TREKHAAK") is True
    assert tow_hitch_from_text("Essential T2 Aut | Trekhaak | Getinte ramen") is True
    assert tow_hitch_from_text("Plus + trekhaak (accessoire)") == "als accessoire"
    assert tow_hitch_from_text("Plus Extended Range") is None
    assert tow_hitch_from_text(None) is None


def test_detail_uses_version_text_for_tow_hitch():
    base = result(variant="Ultra Extended Range + luchtvering + electr trekhaak")
    vdp = {"Vehicle": {"Details": {**base["Vehicle"], "Retailer": {}}, "StandardEquipment": [{"Name": "Warmtepomp"}]}}
    detail = summarize_detail(vdp)
    assert detail["flags"]["tow_hitch"] is True
    assert detail["flags"]["evidence"]["tow_hitch"] == ["versie: Ultra Extended Range + luchtvering + electr trekhaak"]
    assert detail["flags"]["heat_pump"] is True


def test_detail_version_tow_hint_without_equipment_list():
    base = result(variant="Plus + TREKHAAK")
    detail = summarize_detail({"Vehicle": {"Details": {**base["Vehicle"], "Retailer": {}}}})
    assert detail["flags"]["tow_hitch"] is True
    assert detail["flags"]["heat_pump"] is None


def test_search_result_tow_hint_from_version_and_options():
    car = summarize_result(result(variant="T6 Recharge Plus Dark + TREKHAAK/B&W"))
    assert car["tow_hitch_hint"] is True
    raw = result()
    raw["Vehicle"]["Physical"]["EquipmentOptions"] = [{"Name": "Trekhaak (als accessoire)", "IsStandard": False}]
    assert summarize_result(raw)["tow_hitch_hint"] == "als accessoire"
    assert summarize_result(result())["tow_hitch_hint"] is None


def _pair(**changes):
    a = summarize_result(result(vin="YV12ZEL93RS050585", dealer="Vermant Antwerpen"))
    b = summarize_result(result(vin="YV12ZEL93RS050580", dealer="Vermant Antwerpen Noord"))
    a["colour"] = b["colour"] = "Cloud Blue"
    b.update(changes)
    return mark_duplicates([a, b])


def test_duplicate_when_price_changed_at_one_site():
    _, b = _pair(price_eur=32900.0)
    assert b["likely_duplicate_of"] is not None
    assert b["duplicate_confidence"] == "middel"
    assert "prijs verschilt" in b["duplicate_signals"]


def test_duplicate_with_small_mileage_difference():
    _, b = _pair(mileage_km=43600)
    assert b["likely_duplicate_of"] is not None
    assert "km bijna gelijk" in b["duplicate_signals"]


def test_exact_match_is_high_confidence():
    _, b = _pair()
    assert b["duplicate_confidence"] == "hoog"
    assert {"VIN op laatste teken na gelijk", "zelfde km", "zelfde prijs", "zelfde kleur", "zelfde dealergroep"} <= set(b["duplicate_signals"])


def test_near_vin_with_different_mileage_is_not_a_duplicate():
    _, b = _pair(mileage_km=12000)
    assert b["likely_duplicate_of"] is None
    assert b["duplicate_confidence"] is None and b["duplicate_signals"] == []


def test_near_vin_with_other_registration_date_is_not_a_duplicate():
    _, b = _pair(first_registration="2024-09-01")
    assert b["likely_duplicate_of"] is None


def test_other_colour_or_group_lowers_confidence():
    _, b = _pair(colour="Onyx Black", dealer="Andere Garage")
    assert b["likely_duplicate_of"] is not None
    assert b["duplicate_confidence"] == "laag"
    assert "andere kleur" in b["duplicate_signals"]


def test_same_vin_is_certain():
    a = summarize_result(result())
    b = summarize_result(result())
    b["mileage_km"] = 1
    mark_duplicates([a, b])
    assert b["duplicate_confidence"] == "zeker"


def test_store_reference_from_storefront_html():
    import pathlib

    from volvo_selekt_mcp.parse import store_reference_from_html

    html = (pathlib.Path(__file__).parent / "fixtures" / "storefront.html").read_text()
    assert store_reference_from_html(html) == "11111111-2222-4333-8444-555555555555"


def test_store_reference_rejects_bad_input():
    import base64
    import json
    import urllib.parse

    from volvo_selekt_mcp.parse import store_reference_from_html

    def page(content: str) -> str:
        return f'<meta name="cw-application-configuration" content="{content}"/>'

    def encode(obj) -> str:
        return base64.b64encode(urllib.parse.quote(json.dumps(obj)).encode()).decode()

    assert store_reference_from_html("<html></html>") is None
    assert store_reference_from_html(page("!!!not base64!!!")) is None
    assert store_reference_from_html(page(base64.b64encode(b"%7Bbroken").decode())) is None
    assert store_reference_from_html(page(encode({"Reference": "../../etc"}))) is None
    assert store_reference_from_html(page(encode(["Reference"]))) is None
    assert store_reference_from_html(None) is None
