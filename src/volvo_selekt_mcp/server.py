"""Read-only MCP server (stdio) for Volvo Selekt Belgium."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from .client import SelektClient, SelektError
from .parse import accessories_list, mark_duplicates, summarize_detail, summarize_result

FUELS = {
    "electric": "Electric",
    "elektrisch": "Electric",
    "phev": "Hybrid Petrol/Electric Plug-in",
    "plug-in": "Hybrid Petrol/Electric Plug-in",
    "petrol": "Petrol",
    "benzine": "Petrol",
    "mild-hybrid": "Petrol Mild Hybrid",
    "diesel": "Diesel",
}
SORTS = {"distance": "Distance", "price_asc": "PriceAscending", "price_desc": "PriceDescending", "mileage_asc": "MileageAscending"}
PAGE_SIZE = 100

mcp = MCPServer(
    name="volvo-selekt",
    log_level="WARNING",
    instructions=(
        "Read-only toegang tot de stock van Volvo Selekt België (officiële Volvo-occasions). "
        "Gebruik search_cars om te zoeken (met lat/lon of postcode voor afstand) en get_car voor uitrusting. "
        "Waarden komen van de dealer; batterij-kWh wordt bij EX30 afgeleid, niet door de API gegeven."
    ),
)
_client: SelektClient | None = None


def client() -> SelektClient:
    global _client
    if _client is None:
        _client = SelektClient()
    return _client


READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_HASH = re.compile(r"^[A-Za-z0-9+/=_-]{20,200}$")


@mcp.tool(annotations=READ_ONLY)
async def search_cars(
    model: Annotated[str | None, Field(description="Volvo-model, bv. 'EX30', 'EC40', 'C40 Recharge', 'EX40', 'XC40 Recharge', 'EX90'")] = None,
    fuel: Annotated[
        Literal["electric", "phev", "petrol", "mild-hybrid", "diesel", "any"],
        Field(description="Brandstof; standaard elektrisch"),
    ] = "electric",
    price_min: Annotated[float | None, Field(description="Minimumprijs in EUR")] = None,
    price_max: Annotated[float | None, Field(description="Maximumprijs in EUR")] = None,
    year_min: Annotated[int | None, Field(description="Vroegste jaar van eerste inschrijving")] = None,
    km_max: Annotated[int | None, Field(description="Maximale kilometerstand")] = None,
    latitude: Annotated[float | None, Field(description="Breedtegraad van je locatie")] = None,
    longitude: Annotated[float | None, Field(description="Lengtegraad van je locatie")] = None,
    postcode: Annotated[str | None, Field(description="Belgische postcode of plaats (alternatief voor lat/lon)")] = None,
    radius_km: Annotated[float | None, Field(description="Straal in km rond de locatie")] = None,
    sort: Annotated[Literal["distance", "price_asc", "price_desc", "mileage_asc"], Field(description="Sortering")] = "distance",
    include_reserved: Annotated[bool, Field(description="Ook gereserveerde wagens tonen")] = True,
    hide_duplicates: Annotated[bool, Field(description="Waarschijnlijke dubbels weglaten i.p.v. enkel markeren")] = False,
    max_results: Annotated[int, Field(ge=1, le=500, description="Maximaal aantal resultaten")] = 100,
) -> dict:
    """Zoek tweedehands Volvo's in de Volvo Selekt-stock van België.

    Geeft per wagen id/url, model/versie, afgeleid EX30-type, prijs, km, eerste inschrijving,
    WLTP-bereik, dealer, gemeente en afstand (als er een locatie is). Waarschijnlijke dubbels
    (zelfde wagen bij meerdere vestigingen) krijgen 'likely_duplicate_of'.
    """
    location_note = None
    if (latitude is None) != (longitude is None):
        raise ValueError("Geef zowel latitude als longitude op")
    if latitude is None and postcode:
        geo = await client().geocode(f"{postcode}, Belgium")
        if not geo:
            raise ValueError(f"Locatie '{postcode}' niet gevonden")
        latitude, longitude = geo.get("Latitude"), geo.get("Longitude")
        location_note = geo.get("AddressDescription")
    if radius_km is not None and latitude is None:
        raise ValueError("radius_km vereist latitude/longitude of postcode")

    facets: dict = {}
    if fuel != "any":
        facets["Fuel"] = [FUELS[fuel]]
    if model:
        facets["Models"] = [model.strip()]
    if price_min is not None:
        facets["OnTheRoadPriceAbove"] = price_min
    if price_max is not None:
        facets["OnTheRoadPriceBelow"] = price_max
    if year_min is not None:
        facets["RegistrationYearAbove"] = year_min
    if km_max is not None:
        facets["MileagesBelow"] = km_max

    filters: dict = {"Vehicle": {"IncludeReservedVehicles": include_reserved, "SelectedFacets": facets}}
    if latitude is not None:
        filters["Location"] = {"Latitude": latitude, "Longitude": longitude, "Distance": radius_km}
    sort_by = SORTS[sort] if (sort != "distance" or latitude is not None) else "PriceAscending"

    cars: list[dict] = []
    total = None
    page = 1
    while len(cars) < max_results:
        body = {"Page": page, "ResultsPerPage": PAGE_SIZE, "SortBy": sort_by, "Filters": filters}
        data = await client().search(body)
        total = data.get("TotalResults") if isinstance(data, dict) else None
        results = data.get("Results") if isinstance(data, dict) else None
        if not results:
            break
        cars.extend(summarize_result(r) for r in results if isinstance(r, dict))
        pages = data.get("TotalPages")
        if not isinstance(pages, int) or page >= pages:
            break
        page += 1

    # Client-side guards, in case the API treats a bound as inclusive/exclusive differently.
    def keep(car: dict) -> bool:
        if price_max is not None and (car["price_eur"] or 0) > price_max:
            return False
        if price_min is not None and (car["price_eur"] or 0) < price_min:
            return False
        if km_max is not None and (car["mileage_km"] or 0) > km_max:
            return False
        if year_min is not None and car["first_registration"] and int(car["first_registration"][:4]) < year_min:
            return False
        if radius_km is not None and car["distance_km"] is not None and car["distance_km"] > radius_km:
            return False
        return True

    cars = mark_duplicates([c for c in cars if keep(c)][:max_results])
    duplicates = sum(1 for c in cars if c["likely_duplicate_of"])
    if hide_duplicates:
        cars = [c for c in cars if not c["likely_duplicate_of"]]
    return {
        "total_matching_api": total,
        "returned": len(cars),
        "likely_duplicates": duplicates,
        "location": {"latitude": latitude, "longitude": longitude, "resolved": location_note} if latitude is not None else None,
        "cars": cars,
    }


def _hash_from_reference_input(car_id: str) -> str | None:
    match = re.search(r"/vehicles/([A-Za-z0-9+/=_-]+)", car_id)
    if match:
        return match.group(1)
    if _HASH.match(car_id) and not _UUID.match(car_id):
        return car_id
    return None


@mcp.tool(annotations=READ_ONLY)
async def get_car(
    car_id: Annotated[str, Field(description="id (hash) of url uit search_cars, of de 'reference'-UUID")],
    include_accessories: Annotated[bool, Field(description="Ook dealer-accessoires opvragen (extra request, vaak niet beschikbaar)")] = True,
) -> dict:
    """Detail van één wagen: volledige uitrusting met vlaggen voor warmtepomp, trekhaak
    (ook 'als accessoire') en 360°-camera, gereserveerd-status, dealercontact, links (Car-Pass)
    en de garantievoorwaarden van het Volvo Selekt-programma."""
    car_id = car_id.strip()
    vehicle_hash = _hash_from_reference_input(car_id)
    if vehicle_hash is None:
        if not _UUID.match(car_id):
            raise ValueError("Onbekend id-formaat")
        vehicle = await client().vehicle_by_reference(car_id)
        if not vehicle or not isinstance(vehicle.get("Hash"), str):
            raise ValueError("Wagen niet gevonden (mogelijk verkocht)")
        vehicle_hash = vehicle["Hash"]
    vdp = await client().vehicle_details_page(vehicle_hash)
    if not vdp:
        raise ValueError("Wagen niet gevonden (mogelijk verkocht)")
    accessories: list[dict] = []
    reference = ((vdp.get("Vehicle") or {}).get("Details") or {}).get("Reference")
    if include_accessories and isinstance(reference, str) and _UUID.match(reference):
        accessories = accessories_list(await client().accessories(reference))
    detail = summarize_detail(vdp, accessories)
    detail["accessories_available"] = bool(accessories)
    return detail



def main() -> None:
    try:
        mcp.run("stdio")
    except SelektError as exc:  # pragma: no cover
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
