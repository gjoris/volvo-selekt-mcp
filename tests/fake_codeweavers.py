"""In-memory stand-in for the Codeweavers API, shaped like the real payloads (2026-12-28).

Used by the BDD scenarios so the MCP tools can be exercised offline and
deterministically. Only the fields the server reads are filled in.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

import httpx

from volvo_selekt_mcp.client import SelektClient

BERLAAR = (51.1025498, 4.6578677)


@dataclass
class Car:
    key: str
    model: str
    variant: str
    fuel: str
    price: float
    km: int
    vin: str
    registered: str
    dealer: str
    town: str
    distance: float
    wltp: float | None = None
    hp: int = 271
    colour: str = "Cloud Blue"
    reserved: bool = False
    options: list[str] = field(default_factory=list)
    standard: list[str] = field(default_factory=list)

    @property
    def hash(self) -> str:
        return f"1{self.key}HASHabcdefghijklmnopqrstuv5"

    @property
    def reference(self) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, self.key))

    def record(self) -> dict:
        return {
            "Vehicle": {
                "Hash": self.hash,
                "Reference": self.reference,
                "Physical": {
                    "Vin": self.vin,
                    "OnTheRoadPrice": self.price,
                    "Mileage": self.km,
                    "IsReserved": self.reserved,
                    "ReservedDate": "2026-12-20T00:00:00Z" if self.reserved else None,
                    "NoLongerAvailable": False,
                    "ExteriorColour": {"Description": self.colour},
                    "InteriorColour": {"Description": "Indigo"},
                    "Registration": {"DateRegisteredWithDvla": f"{self.registered}T00:00:00Z"},
                    "EquipmentOptions": [{"Name": o, "IsStandard": False} for o in self.options],
                    "ExternalLinks": [{"Url": "https://public.car-pass.be/vhr/x", "Type": "VehicleAuditing", "Provider": "CarPass"}],
                    "EnvironmentalData": {"Battery": {"RangeConsumption": {"Combined": self.wltp}, "Health": {"Percentage": 98.0}}},
                },
                "Specification": {"Model": self.model, "Variant": self.variant, "FuelType": self.fuel, "BrakeHorsePower": self.hp},
                "Marketing": {"Features": [{"Label": "Fuel", "DisplayLabel": "Brandstof", "DisplayValue": self.fuel}]},
            },
            "Retailer": {
                "Name": self.dealer,
                "Address": {"Line1": "Straat 1", "TownCity": self.town, "Postcode": "2800"},
                "Contacts": [{"Type": "Email", "Value": "selekt@example.be"}, {"Type": "Telephone", "Value": "+32 15 00 00 00"}],
                "Website": "https://dealer.example.be",
            },
            "DistanceFromLocation": {"Value": self.distance},
        }


STOCK = [
    Car("mech1", "EX30", "Extended Range", "Electric", 31990, 43432, "YV12ZEL97RS065347", "2024-08-12",
        "Vermant Selekt Center", "Mechelen", 16.2, wltp=475, standard=["Warmtepomp", "360°-camera met 3D-weergave"]),
    Car("antw1", "EX30", "Plus Extended Range", "Electric", 33900, 14849, "YV12ZEL93RS050585", "2024-10-03",
        "Vermant Antwerpen", "Antwerpen", 18.3, wltp=476),
    Car("brec1", "EX30", "Plus Extended Range", "Electric", 33900, 14849, "YV12ZEL93RS050580", "2024-10-03",
        "Vermant Antwerpen Noord", "Brecht", 21.0, wltp=476),
    Car("beve1", "EX30", "Single Motor Extended Range Plus 015601", "Electric", 34990, 25800, "YV12ZEL99RS015601",
        "2024-05-13", "De Keulenaer Beveren", "Beveren-Kruibeke-Zwijndrecht", 29.3, wltp=476),
    Car("leuv1", "EX30", "Plus + trekhaak", "Electric", 33899, 18060, "YV12ZEM19T2607936", "2025-10-20",
        "ACB Leuven", "Leuven-Heverlee", 30.4, wltp=335, reserved=True),
    Car("leuv2", "EX40", "Plus Single Motor Extended Range", "Electric", 45900, 9000, "YV1XZEBU9V2867971", "2025-03-01",
        "ACB Leuven", "Leuven-Heverlee", 30.4, wltp=575, hp=252),
    Car("lieg1", "EX90", "Twin Motor Plus 7 Zitplaatsen", "Electric", 71990, 28700, "YV1TFEVB6SG017036", "2025-07-29",
        "Volvo Liège", "Liège", 95.0, wltp=600, hp=407),
    Car("mech2", "XC60", "T6 Plug-in Hybrid AWD Plus", "Hybrid Petrol/Electric Plug-in", 52000, 30000, "YV1UZL1V5S1000001",
        "2024-02-01", "Vermant Selekt Center", "Mechelen", 16.2, hp=350),
]


class FakeCodeweavers:
    """httpx transport handler; keeps a log of requests for assertions."""

    def __init__(self, ignore_facets: set[str] | None = None) -> None:
        self.ignore_facets = ignore_facets or set()
        self.requests: list[httpx.Request] = []
        self.searches: list[dict] = []

    def client(self) -> SelektClient:
        client = SelektClient(transport=httpx.MockTransport(self))
        client.min_interval = 0.0  # the >= 1 s floor is unit-tested; scenarios stay fast
        return client

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/api/guest/initialise/proposal":
            return httpx.Response(200, json={"UserToken": "guest-token", "SessionExpiryDetails": {"ExpiresIn": 1200000}})
        if request.headers.get("X-CW-CustomerToken") != "guest-token":
            return httpx.Response(401, json={"Error": {"Code": "11020", "TechnicalMessage": "No authentication credentials"}})
        if path == "/api/vehicles/search-with-facets":
            return self.search(json.loads(request.content))
        if path == "/api/addresses/geolocation/search":
            query = json.loads(request.content)["AddressDescription"]
            if query.startswith("2590"):
                return httpx.Response(200, json={"Results": [
                    {"AddressDescription": "2590 Berlaar, België", "Latitude": BERLAAR[0], "Longitude": BERLAAR[1]}]})
            return httpx.Response(200, json={"Results": []})
        for car in STOCK:
            if path.endswith(f"/vehicle-details-page/{car.hash}"):
                return httpx.Response(200, json=self.details(car))
            if path == f"/api/vehicles/by-reference/{car.reference}":
                return httpx.Response(200, json=car.record()["Vehicle"])
            if path == f"/api/vehicles/by-reference/{car.reference}/accessories":
                if car.key == "mech1":
                    return httpx.Response(200, json={"Accessories": [{"Name": "Trekhaak, afneembaar"}]})
                return httpx.Response(404, json={"Error": {"Code": "71107", "TechnicalMessage": "Unknown dealerId"}})
        return httpx.Response(404, json={"Error": {"Code": "71000", "TechnicalMessage": "Not found"}})

    def search(self, body: dict) -> httpx.Response:
        self.searches.append(body)
        facets = {k: v for k, v in body["Filters"]["Vehicle"]["SelectedFacets"].items() if k not in self.ignore_facets}
        location = body["Filters"].get("Location")
        cars = []
        for car in STOCK:
            if "Fuel" in facets and car.fuel not in facets["Fuel"]:
                continue
            if "Models" in facets and car.model not in facets["Models"]:
                continue
            if "OnTheRoadPriceAbove" in facets and car.price < facets["OnTheRoadPriceAbove"]:
                continue
            if "OnTheRoadPriceBelow" in facets and car.price > facets["OnTheRoadPriceBelow"]:
                continue
            if "RegistrationYearAbove" in facets and int(car.registered[:4]) < facets["RegistrationYearAbove"]:
                continue
            if "MileagesBelow" in facets and car.km > facets["MileagesBelow"]:
                continue
            distance = location.get("Distance") if location and "Distance" not in self.ignore_facets else None
            if distance is not None and car.distance > distance:
                continue
            if not body["Filters"]["Vehicle"].get("IncludeReservedVehicles", True) and car.reserved:
                continue
            cars.append(car)
        sort = body.get("SortBy")
        if sort == "Distance":
            cars.sort(key=lambda c: c.distance)
        elif sort == "PriceDescending":
            cars.sort(key=lambda c: -c.price)
        elif sort == "MileageAscending":
            cars.sort(key=lambda c: c.km)
        else:
            cars.sort(key=lambda c: c.price)
        size, page = body["ResultsPerPage"], body["Page"]
        chunk = cars[(page - 1) * size: page * size]
        records = [c.record() for c in chunk]
        if not location:
            for record in records:
                record.pop("DistanceFromLocation")
        return httpx.Response(200, json={
            "TotalResults": len(cars),
            "TotalPages": max(1, -(-len(cars) // size)),
            "VehiclesSearched": len(STOCK),
            "FacetCategories": {"Fuel": {"Enabled": True}},
            "Results": records,
        })

    @staticmethod
    def details(car: Car) -> dict:
        record = car.record()
        details = {**record["Vehicle"], "Retailer": record["Retailer"]}
        return {
            "Vehicle": {
                "Details": details,
                "EnvironmentalData": {"Battery": {"RangeConsumption": {"Combined": car.wltp, "City": 590.0},
                                                  "EnergyConsumption": {"Combined": 17.5}}},
                "StandardEquipment": [{"Name": n} for n in car.standard],
            },
            "Content": {"ApprovedUsedInformation": {
                "Title": "Voordelen Volvo Selekt",
                "Information": {"Fields": {"Values": [{"Value": "<ol><li><b>Tot 2 jaar garantie</b> &#8211; zonder kilometerbeperking</li></ol>"}]}},
            }},
        }
