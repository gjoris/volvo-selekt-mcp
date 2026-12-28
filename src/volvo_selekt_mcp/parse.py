"""Pure functions that turn Codeweavers JSON into compact, model-friendly dicts.

Everything here treats the API payload as untrusted data: values are read,
type-checked and copied. Nothing is ever evaluated or executed.
"""

from __future__ import annotations

import base64
import binascii
import html
import json
import re
import urllib.parse
from html.parser import HTMLParser
from typing import Any

SITE = "https://selekt.volvocars.be"
# Angular route: <base href /nl-BE/store/> + <searchSlug>/vehicles/<hash>; default slug is "all".
VEHICLE_URL = SITE + "/nl-BE/store/all/vehicles/{hash}"


def _get(obj: Any, *path: str, default: Any = None) -> Any:
    """Safe nested dict lookup."""
    for key in path:
        if not isinstance(obj, dict):
            return default
        obj = obj.get(key)
        if obj is None:
            return default
    return obj


def _str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _int(value: Any) -> int | None:
    number = _num(value)
    return int(number) if number is not None else None


def _date(value: Any) -> str | None:
    text = _str(value)
    if not text or text.startswith("0001-"):
        return None
    return text[:10]


# --------------------------------------------------------------------------- EX30


EX30_TYPES = {
    "single_motor": {"label": "Single Motor (standaard batterij)", "battery_kwh_est": 51, "wltp_km_est": 337},
    "extended_range": {"label": "Single Motor Extended Range", "battery_kwh_est": 69, "wltp_km_est": 475},
    "twin_motor": {"label": "Twin Motor Performance (AWD)", "battery_kwh_est": 69, "wltp_km_est": 450},
}


def ex30_type(model: str | None, variant: str | None, wltp_km: float | None, power_hp: float | None) -> dict | None:
    """Derive the EX30 drivetrain/battery type.

    The API never fills battery capacity, so we infer from (in order) the
    version text, the WLTP range and the power output.
    """
    if not model or "EX30" not in model.upper():
        return None
    text = (variant or "").lower()

    def result(key: str, basis: str) -> dict:
        return {"type": key, **EX30_TYPES[key], "basis": basis}

    if re.search(r"twin|4x4|awd|cross country|\bcc\b|performance", text):
        return result("twin_motor", "versietekst")
    if re.search(r"extended|ext\.? ?range|\ber\b|long range", text):
        return result("extended_range", "versietekst")
    if re.search(r"srsm|standard range|standaard", text):
        return result("single_motor", "versietekst")
    if power_hp is not None and power_hp >= 400:
        return result("twin_motor", "vermogen")
    if wltp_km is not None:
        if wltp_km >= 420:
            return result("extended_range", "WLTP")
        if wltp_km <= 370:
            return result("single_motor", "WLTP")
    return {"type": "unknown", "label": "onbekend", "battery_kwh_est": None, "wltp_km_est": None, "basis": None}


# --------------------------------------------------------------------------- search


def vehicle_url(vehicle_hash: str | None) -> str | None:
    if not vehicle_hash or not re.fullmatch(r"[A-Za-z0-9+/=_-]+", vehicle_hash):
        return None
    return VEHICLE_URL.format(hash=vehicle_hash)


def wltp_km(vehicle: dict) -> float | None:
    rng = _num(_get(vehicle, "Physical", "EnvironmentalData", "Battery", "RangeConsumption", "Combined"))
    if rng:
        return rng
    for feature in _get(vehicle, "Marketing", "Features", default=[]) or []:
        if isinstance(feature, dict) and feature.get("Label") in ("Battery Range", "Range"):
            match = re.search(r"\d+", str(feature.get("Value") or ""))
            if match:
                return float(match.group(0))
    return None


def summarize_result(result: dict) -> dict:
    """One search hit -> compact dict."""
    vehicle = result.get("Vehicle") if isinstance(result, dict) else None
    vehicle = vehicle if isinstance(vehicle, dict) else {}
    physical = vehicle.get("Physical") or {}
    spec = vehicle.get("Specification") or {}
    retailer = result.get("Retailer") or vehicle.get("Retailer") or {}

    model = _str(spec.get("Model"))
    variant = _str(spec.get("Variant"))
    power = _num(spec.get("BrakeHorsePower"))
    wltp = wltp_km(vehicle)
    distance = _num(_get(result, "DistanceFromLocation", "Value"))
    if distance is None:
        distance = _num(_get(retailer, "DistanceFromLocation", "Value"))

    out = {
        "id": _str(vehicle.get("Hash")),
        "reference": _str(vehicle.get("Reference")),
        "url": vehicle_url(_str(vehicle.get("Hash"))),
        "vin": _str(physical.get("Vin")),
        "model": model,
        "version": variant,
        "fuel": _str(spec.get("FuelType")),
        "power_hp": _int(power),
        "drive": _str(spec.get("Drive")),
        "price_eur": _num(physical.get("OnTheRoadPrice") or spec.get("OnTheRoadPrice")),
        "mileage_km": _int(physical.get("Mileage")),
        "first_registration": _date(_get(physical, "Registration", "DateRegisteredWithDvla")),
        "model_year": _str(spec.get("ModelYear")),
        "wltp_km": _int(wltp),
        "battery_health_pct": _num(_get(physical, "EnvironmentalData", "Battery", "Health", "Percentage")),
        "colour": _str(_get(physical, "ExteriorColour", "Description")),
        "reserved": physical.get("IsReserved") if isinstance(physical.get("IsReserved"), bool) else None,
        # Quick hint from version text and dealer options in the search payload; None = not mentioned
        # (the search payload has no full equipment list, so None does not mean "no tow hitch").
        "tow_hitch_hint": _best_tow(
            [tow_hitch_from_text(variant)]
            + [
                _tow_kind(str(o.get("Name") or ""), "options")
                for o in physical.get("EquipmentOptions") or []
                if isinstance(o, dict)
            ]
        ),
        "dealer": _str(retailer.get("Name")),
        "town": _str(_get(retailer, "Address", "TownCity")),
        "postcode": _str(_get(retailer, "Address", "Postcode")),
        "distance_km": distance,
    }
    ex30 = ex30_type(model, variant, wltp, power)
    if ex30:
        out["ex30_type"] = ex30
    return out


def _vin_stem(vin: str | None) -> str | None:
    if not vin or len(vin) < 11:
        return None
    return vin[:-1].upper()


def _dealer_group(dealer: str | None) -> str | None:
    return dealer.split()[0].lower() if dealer and dealer.split() else None


def _duplicate_signals(original: dict, car: dict) -> list[str] | None:
    """Signals that ``car`` is a relisting of ``original``, or None if it is not.

    Required: the VIN without its last character matches, the first-registration
    dates do not contradict each other and the km are within max(250 km, 1 %).
    Everything else only lowers the confidence.
    """
    stem = _vin_stem(car.get("vin"))
    if not stem or stem != _vin_stem(original.get("vin")):
        return None
    km_a, km_b = original.get("mileage_km"), car.get("mileage_km")
    if km_a is None or km_b is None or abs(km_a - km_b) > max(250, 0.01 * max(km_a, km_b)):
        return None
    reg_a, reg_b = original.get("first_registration"), car.get("first_registration")
    if reg_a and reg_b and reg_a != reg_b:
        return None
    signals = ["VIN op laatste teken na gelijk"]
    signals.append("zelfde km" if km_a == km_b else "km bijna gelijk")
    signals.append("zelfde inschrijving" if reg_a and reg_b else "inschrijving onbekend")
    signals.append("zelfde prijs" if original.get("price_eur") == car.get("price_eur") else "prijs verschilt")
    if original.get("colour") and car.get("colour"):
        signals.append("zelfde kleur" if original["colour"] == car["colour"] else "andere kleur")
    group_a, group_b = _dealer_group(original.get("dealer")), _dealer_group(car.get("dealer"))
    if group_a and group_b:
        signals.append("zelfde dealergroep" if group_a == group_b else "andere dealergroep")
    return signals


_WEAK_SIGNALS = {"km bijna gelijk", "inschrijving onbekend", "prijs verschilt", "andere kleur", "andere dealergroep"}


def mark_duplicates(cars: list[dict]) -> list[dict]:
    """Flag likely duplicate listings in place.

    Some dealer groups (seen at Vermant) list the same car at several sites,
    with a VIN that differs only in the last character. The first car in the
    list (closest when sorted by distance) is kept as the original. Each
    duplicate gets ``duplicate_signals`` and ``duplicate_confidence``:
    "zeker" (same VIN), "hoog" (no weak signal), "middel" (one) or "laag".
    """
    by_vin: dict[str, dict] = {}
    by_stem: dict[str, list[dict]] = {}
    for car in cars:
        car["likely_duplicate_of"] = None
        car["duplicate_confidence"] = None
        car["duplicate_signals"] = []
        vin = (car.get("vin") or "").upper()
        match, signals, confidence = None, None, None
        if vin and vin in by_vin:
            match, signals, confidence = by_vin[vin], ["zelfde VIN"], "zeker"
        else:
            for candidate in by_stem.get(_vin_stem(vin) or "", []):
                found = _duplicate_signals(candidate, car)
                if found is not None:
                    weak = sum(1 for s in found if s in _WEAK_SIGNALS)
                    match, signals = candidate, found
                    confidence = "hoog" if weak == 0 else "middel" if weak == 1 else "laag"
                    break
        if match is not None and signals is not None:
            car["likely_duplicate_of"] = match.get("id")
            car["duplicate_confidence"] = confidence
            car["duplicate_signals"] = signals
            car["duplicate_reason"] = f"{', '.join(signals)}: zelfde wagen als {match.get('dealer')} ({match.get('vin')})"
            continue
        if vin:
            by_vin[vin] = car
            stem = _vin_stem(vin)
            if stem:
                by_stem.setdefault(stem, []).append(car)
    return cars


# --------------------------------------------------------------------------- detail


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:  # noqa: ARG002
        if tag in ("li", "p", "br", "div", "tr"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data.replace("\n", " "))


def html_to_text(raw: str | None) -> str | None:
    """Strip markup from untrusted HTML; returns plain text only."""
    if not raw:
        return None
    parser = _TextExtractor()
    parser.feed(html.unescape(str(raw)) if "&lt;" in str(raw) else str(raw))
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    return text[:4000] or None


HEAT_PUMP = re.compile(r"warmtepomp|heat ?pump|pompe [àa] chaleur|w[äa]rmepumpe", re.I)
TOW_HITCH = re.compile(r"trekhaak|trekhaak|towbar|tow ?bar|tow ?hitch|towing|attelage|anh[äa]ngerkupplung", re.I)
ACCESSORY = re.compile(r"accessoire|accessory|achteraf|dealer.?fit", re.I)
PREPARATION = re.compile(r"voorbereiding|voorbereid|pr[ée]paration|pr[ée]vu pour|prepared|vorbereitung", re.I)
CAMERA_360 = re.compile(r"360", re.I)


def _tow_rank(value: bool | str | None) -> int:
    """Order of tow-hitch evidence: a fitted hitch beats an accessory beats a preparation."""
    return {"voorbereiding": 1, "als accessoire": 2}.get(value, 3) if isinstance(value, str) else (3 if value else 0)


def _tow_kind(text: str, source: str = "") -> bool | str | None:
    """Classify one text that may mention a tow hitch; None when it doesn't."""
    if not TOW_HITCH.search(text):
        return None
    if PREPARATION.search(text):
        return "voorbereiding"
    if ACCESSORY.search(text) or source == "accessories":
        return "als accessoire"
    return True


def tow_hitch_from_text(text: str | None) -> bool | str | None:
    """Tow hitch mentioned in free text such as the version ("... + TREKHAAK").

    A "+" in the version lists equipment of that car (seen at Vermant, Rutten,
    Automobilia on 2026-12-28), so it counts as fitted unless the text itself
    says accessory or preparation.
    """
    return _tow_kind(text) if text else None


def _best_tow(values: list[bool | str | None]) -> bool | str | None:
    found = [v for v in values if v is not None]
    return max(found, key=_tow_rank) if found else None


def equipment_flags(items: list[dict]) -> dict:
    """Flags for heat pump, tow hitch and 360° camera.

    Each flag is True/False, or None when the dealer published no equipment
    list at all (then absence proves nothing).
    """
    if not items:
        return {"heat_pump": None, "tow_hitch": None, "camera_360": None, "evidence": {}}
    evidence: dict[str, list[str]] = {"heat_pump": [], "tow_hitch": [], "camera_360": []}
    tow_kinds: list[bool | str | None] = []
    for item in items:
        name = item.get("name") or ""
        source = item.get("source") or ""
        if HEAT_PUMP.search(name):
            evidence["heat_pump"].append(name)
        kind = _tow_kind(name, source)
        if kind is not None:
            evidence["tow_hitch"].append(name)
            tow_kinds.append(kind)
        if CAMERA_360.search(name) and re.search(r"camera|cam|view|zicht|surround", name, re.I):
            evidence["camera_360"].append(name)
    tow = _best_tow(tow_kinds)
    return {
        "heat_pump": bool(evidence["heat_pump"]),
        "tow_hitch": tow if tow is not None else False,
        "camera_360": bool(evidence["camera_360"]),
        "evidence": {k: v for k, v in evidence.items() if v},
    }


def _equipment_list(raw: Any, source: str) -> list[dict]:
    out = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        name = _str(item.get("Name")) or _str(item.get("Description"))
        if not name:
            continue
        entry: dict[str, Any] = {"name": name[:200], "source": source}
        if source == "options" and item.get("IsStandard") is False:
            entry["optional"] = True
        out.append(entry)
    return out


def summarize_detail(vdp: dict, accessories: list[dict] | None = None) -> dict:
    """Vehicle-details-page payload -> detail dict."""
    vehicle_block = vdp.get("Vehicle") if isinstance(vdp, dict) else None
    vehicle_block = vehicle_block if isinstance(vehicle_block, dict) else {}
    details = vehicle_block.get("Details") or {}
    physical = details.get("Physical") or {}
    retailer = details.get("Retailer") or {}

    base = summarize_result({"Vehicle": details, "Retailer": retailer})
    env = vehicle_block.get("EnvironmentalData") or physical.get("EnvironmentalData") or {}
    wltp = _num(_get(env, "Battery", "RangeConsumption", "Combined")) or base.get("wltp_km")
    base["wltp_km"] = _int(wltp)
    base["wltp_city_km"] = _int(_get(env, "Battery", "RangeConsumption", "City"))
    base["consumption_kwh_100km"] = _num(_get(env, "Battery", "EnergyConsumption", "Combined"))
    base.pop("distance_km", None)
    base.pop("tow_hitch_hint", None)
    if base.get("ex30_type"):
        spec = details.get("Specification") or {}
        base["ex30_type"] = ex30_type(base["model"], base["version"], wltp, _num(spec.get("BrakeHorsePower")))

    equipment = _equipment_list(vehicle_block.get("StandardEquipment"), "standard")
    names = {e["name"].lower() for e in equipment}
    for extra in _equipment_list(physical.get("EquipmentOptions"), "options"):
        if extra["name"].lower() not in names:
            equipment.append(extra)
            names.add(extra["name"].lower())
    for acc in accessories or []:
        if acc["name"].lower() not in names:
            equipment.append(acc)

    flags = equipment_flags(equipment)
    version_tow = tow_hitch_from_text(base.get("version"))
    if version_tow is not None:
        flags["evidence"].setdefault("tow_hitch", []).append(f"versie: {base['version']}")
        if flags["tow_hitch"] is None or _tow_rank(version_tow) > _tow_rank(flags["tow_hitch"]):
            flags["tow_hitch"] = version_tow

    features = {}
    for feature in _get(details, "Marketing", "Features", default=[]) or []:
        if isinstance(feature, dict) and feature.get("DisplayLabel"):
            features.setdefault(str(feature["DisplayLabel"]), _str(feature.get("DisplayValue")))

    contacts = {}
    for contact in retailer.get("Contacts") or []:
        if isinstance(contact, dict) and contact.get("Type") in ("Email", "Telephone"):
            contacts.setdefault(contact["Type"].lower(), _str(contact.get("Value")))

    links = []
    for link in physical.get("ExternalLinks") or []:
        if isinstance(link, dict) and str(link.get("Url", "")).startswith("https://"):
            links.append({"provider": _str(link.get("Provider")), "type": _str(link.get("Type")), "url": link["Url"]})

    programme = None
    info = _get(vdp, "Content", "ApprovedUsedInformation")
    if isinstance(info, dict):
        texts = [
            html_to_text(v.get("Value"))
            for v in _get(info, "Information", "Fields", "Values", default=[]) or []
            if isinstance(v, dict)
        ]
        programme = {"title": _str(info.get("Title")), "text": "\n".join(t for t in texts if t) or None}

    base.update(
        {
            "reserved": physical.get("IsReserved") if isinstance(physical.get("IsReserved"), bool) else None,
            "reserved_date": _date(physical.get("ReservedDate")),
            "no_longer_available": physical.get("NoLongerAvailable")
            if isinstance(physical.get("NoLongerAvailable"), bool)
            else None,
            "interior": _str(_get(physical, "InteriorColour", "Description")),
            "vat_status": _str(physical.get("VatStatus")),
            "date_in_stock": _date(physical.get("DateRetailerReceivedVehicle")),
            "flags": flags,
            "equipment": [e["name"] + (" (accessoire)" if e["source"] == "accessories" else "") for e in equipment],
            "features": features,
            "dealer_address": ", ".join(
                x
                for x in (
                    _str(_get(retailer, "Address", "Line1")),
                    _str(_get(retailer, "Address", "Postcode")),
                    _str(_get(retailer, "Address", "TownCity")),
                )
                if x
            )
            or None,
            "dealer_contact": contacts,
            "dealer_website": _str(retailer.get("Website")),
            "links": links,
            "warranty": {
                "vehicle_specific": None,
                "note": "De API geeft geen garantie per wagen; hieronder de algemene Volvo Selekt-voorwaarden.",
                "programme": programme,
            },
        }
    )
    return base


def accessories_list(payload: Any) -> list[dict]:
    """Accessories endpoint -> equipment items with source 'accessories'."""
    items: list[Any] = []
    if isinstance(payload, dict):
        for key in ("Accessories", "Results", "Items"):
            if isinstance(payload.get(key), list):
                items = payload[key]
                break
    elif isinstance(payload, list):
        items = payload
    out = []
    for item in items:
        if isinstance(item, dict):
            name = _str(item.get("Name")) or _str(item.get("Description"))
            if name:
                out.append({"name": name[:200], "source": "accessories"})
    return out


# --------------------------------------------------------------------------- storefront config

_CONFIG_META = re.compile(r'<meta\s+name="cw-application-configuration"\s+content="([A-Za-z0-9+/=]+)"', re.I)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def store_reference_from_html(page: str | None) -> str | None:
    """Store reference from the storefront's cw-application-configuration meta tag.

    The tag holds base64 of a URL-encoded JSON object. The page is untrusted:
    it is only searched with a regex and decoded as data, never executed.
    """
    match = _CONFIG_META.search(page or "")
    if not match:
        return None
    try:
        config = json.loads(urllib.parse.unquote(base64.b64decode(match.group(1), validate=True).decode("utf-8")))
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    reference = config.get("Reference") if isinstance(config, dict) else None
    return reference if isinstance(reference, str) and _UUID.match(reference) else None
