# volvo-selekt-mcp

[![tests](https://github.com/gjoris/volvo-selekt-mcp/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/gjoris/volvo-selekt-mcp/actions/workflows/tests.yml?query=branch%3Amain)
[![release](https://github.com/gjoris/volvo-selekt-mcp/actions/workflows/release.yml/badge.svg)](https://github.com/gjoris/volvo-selekt-mcp/actions/workflows/release.yml)
[![latest release](https://img.shields.io/github/v/release/gjoris/volvo-selekt-mcp)](https://github.com/gjoris/volvo-selekt-mcp/releases/latest)
[![coverage](https://img.shields.io/badge/coverage-100%25%20line%20%2B%20branch%20(gate)-brightgreen)](CONTRIBUTING.md#how-we-work)
[![python](https://img.shields.io/badge/python-3.12%2B-blue)](pyproject.toml)
[![license](https://img.shields.io/github/license/gjoris/volvo-selekt-mcp)](LICENSE)

Read-only MCP server (stdio) for the used-car stock of **Volvo Selekt Belgium**
(<https://selekt.volvocars.be>), Volvo's official approved-used programme.

The website itself contains no stock: the Angular storefront loads everything from
the Codeweavers JSON API at `services.codeweavers.net`. This server calls that API
directly, with a guest token, and returns compact JSON.

## Tools

| Tool | What it does |
|------|--------------|
| `search_cars` | Filters: `model`, `fuel` (default `electric`), `price_min`/`price_max`, `year_min` (first registration), `km_max`, `latitude`+`longitude` **or** `postcode`, `radius_km`, `sort`, `include_reserved`, `hide_duplicates`, `max_results`. Each car comes back with `id`/`url`, model/version, the derived `ex30_type`, price, km, first registration, WLTP, battery health, dealer, town and `distance_km`. Likely duplicates get `likely_duplicate_of` and `duplicate_reason`. |
| `get_car` | Takes an `id`, a `url` or a `reference` UUID. Returns the full equipment list, the `flags` `heat_pump`, `tow_hitch` (`true`/`false`/`"als accessoire"`) and `camera_360` (with the matching equipment lines as `evidence`), `reserved`/`reserved_date`/`no_longer_available`, dealer contact, Car-Pass link and the Volvo Selekt programme warranty text. |

The tools return Dutch messages and field values where they come from the site.

### Derived fields

- **EX30 type.** The API never fills in battery capacity. `ex30_type` is derived
  from the version text first, then the power (≥400 hp means Twin Motor), then
  WLTP (≥420 km means Extended Range, ≤370 km means Single Motor). `basis` says
  which one was used. The kWh figures are estimates: Single Motor ±51 kWh/≈337 km,
  Extended Range 69 kWh/≈475 km, Twin Motor 69 kWh/≈450 km.
- **Duplicates.** Some dealer groups (Vermant) list one car at several sites,
  with a VIN that differs only in the last character. A car counts as a duplicate
  of an earlier result when the whole VIN matches (`duplicate_confidence: "zeker"`),
  or when all of these hold: the VIN matches apart from its last character, the km
  are within max(250 km, 1 %), and the first-registration dates do not differ.
  Price, colour and dealer group only set the confidence: `"hoog"` when everything
  matches, `"middel"` with one weak signal (for example "prijs verschilt"), `"laag"`
  with more. The signals are in `duplicate_signals`. With `sort=distance` the
  closest listing is kept as the original.
- **Equipment flags** are regex matches on the equipment names (Dutch, English,
  French, German). If a dealer publishes no equipment list, the flags are `null`
  (unknown), not `false`.
- **Tow hitch** (`tow_hitch`) is `true` (fitted), `"als accessoire"` (dealer
  accessory or fitted afterwards), `"voorbereiding"` (only prepared for one) or
  `false`. The equipment list, the dealer options and the version text are all
  checked; a fitted hitch wins over an accessory, which wins over a preparation.
  Dealers often list extras in the version ("+ TREKHAAK", "| Trekhaak |"); that
  counts as fitted. `search_cars` already returns `tow_hitch_hint` from the version
  text and dealer options in the search payload (`null` = not mentioned, which does
  not prove there is none). On 2026-12-28, of 500 cars: 52 fitted, 17 accessory,
  8 preparation.
- **Warranty.** The API has no warranty per car. `warranty.programme` holds the
  generic Selekt terms that the site shows on every detail page.

## Install

From a clone:

```bash
git clone https://github.com/gjoris/volvo-selekt-mcp.git ~/Development/volvo-selekt-mcp
cd ~/Development/volvo-selekt-mcp
uv sync
claude mcp add --scope user volvo-selekt -- uv run --quiet --directory ~/Development/volvo-selekt-mcp volvo-selekt-mcp
```

Or straight from a GitHub release (no clone needed):

```bash
claude mcp add --scope user volvo-selekt -- uvx --from "git+https://github.com/gjoris/volvo-selekt-mcp@v1.0.0" volvo-selekt-mcp
```

Environment variables (optional):

- `VOLVO_SELEKT_MIN_INTERVAL`: seconds between requests (default `1.2`, floor `1.0`).
- `VOLVO_SELEKT_STORE_REFERENCE`: Codeweavers store id (default: Belgian Selekt store).
  If the API returns the "unknown store" answer (no vehicles searched, every facet
  disabled), the server reads the current id once from the `cw-application-configuration`
  meta tag of the storefront page (base64 of URL-encoded JSON, key `Reference`) and
  retries. It loads the website at most once per process because of the rate limit.

## Tests

```bash
uv run pytest                                   # offline: unit + BDD, fails below 100 % line and branch coverage
uv run pytest -m live --no-cov                  # live contract tests against Codeweavers (~15 s)
uv run python scripts/smoke_stdio.py --detail   # live: spawns server over stdio, EVs within 50 km of Berlaar
```

The offline suite has three layers:

- **BDD scenarios** (`tests/features/*.feature`, steps in `tests/test_bdd.py`) describe
  the two tools from a buyer's point of view: radius and postcode search, filters,
  duplicates, paging, sorting, invalid input, equipment flags, reservations and
  warranty. They run against `tests/fake_codeweavers.py`, an in-memory API with a
  small stock shaped like the real payloads.
- **Unit tests** (`tests/test_parse.py`, `tests/test_client.py`, `tests/test_edges.py`)
  cover parsing, the token flow, the throttle, error messages and odd payloads.
- **Coverage gate:** `pytest` fails when line or branch coverage of
  `src/volvo_selekt_mcp` drops below 100 %. Nothing is excluded with `pragma: no cover`.

The live contract tests (`tests/test_live.py`) check what the server depends on:

- `test_guest_token_flow`: the guest token can still be fetched without credentials
  and has a plausible lifetime.
- One test per search facet (`Fuel`, `Models`, `OnTheRoadPriceBelow/Above`,
  `RegistrationYearAbove`, `MileagesBelow`, `Location.Distance`): the facet must
  lower `TotalResults` compared with an unfiltered search. The API ignores unknown
  facet names silently (checked on 2026-12-28: a bogus facet returned 927 of 927
  cars), so a renamed facet shows up here as "did not narrow results".
- Postcode geocoding still resolves 2590 to Berlaar.

When `test_guest_token_flow` fails, open selekt.volvocars.be in a browser with the
developer tools open, and compare the request to `/api/guest/initialise/proposal`
(body, headers) with `SelektClient.new_guest_session`. When a facet test fails,
look up the new name in the `mapVehicle` function of the storefront's `main.*.js`.

## How the API works (as found on 2026-12-28)

1. `POST /api/guest/initialise/proposal` with body `{"ApiKey": null}` returns
   `UserToken` plus `SessionExpiryDetails.ExpiresIn` (1,200,000 ms = 20 min).
2. Every call sends the headers `X-CW-CustomerToken: <token>` and
   `X-CW-DigitalRetailStoreReference: 9534a40d-78b1-402b-9db5-49ffb321b868`.
   The second value comes from the `cw-application-configuration` meta tag of the site.
3. `POST /api/vehicles/search-with-facets` takes the body
   `{Page, ResultsPerPage, SortBy, Filters:{Vehicle:{IncludeReservedVehicles, SelectedFacets:{Fuel, Models, OnTheRoadPriceAbove/Below, RegistrationYearAbove, MileagesBelow}}, Location:{Latitude, Longitude, Distance}}}`.
   The API computes `DistanceFromLocation` itself.
4. `GET /api/digital-retail-store/<store>/vehicle-details-page/<hash>` returns the
   details, WLTP, standard equipment and the Selekt content block.
5. `POST /api/addresses/geolocation/search` with `{"AddressDescription": "2590, Belgium"}`
   turns a postcode into coordinates.
6. `GET /api/vehicles/by-reference/<uuid>/accessories` returns dealer accessories. It
   often answers 404 ("Unknown dealerId"); the server treats that as "no data".

Ad URLs have the form `https://selekt.volvocars.be/nl-BE/store/all/vehicles/<hash>`
(Angular route `<searchSlug>/vehicles/:vehicleHash` under base href `/nl-BE/store/`,
default slug `all`). Checked in a browser on 2026-12-28. The website sits behind a CloudFront rate limit: too many page
loads from one IP return HTTP 429 with only a request id (a UUID) as body. The API
host `services.codeweavers.net` is separate and was not affected.

## Fragile parts

- **Token flow.** It is not a documented API. If Codeweavers starts requiring an
  `ApiKey`, a captcha or a cookie for guest initialisation, everything breaks.
  The error then names the HTTP status and the Codeweavers error code and message,
  and points here. The token is refreshed one minute before it expires and once
  more on any 401. `uv run pytest -m live` checks the flow.
- **Codeweavers dependency.** The store reference, header names and request
  shape come from the minified storefront bundle. A redeploy can rename facets
  (for example `MileagesBelow`) without notice. Unknown facet names are ignored
  silently, so the API would return results without that filter. The server
  checks price, km, year and radius again on its own side, and the live contract
  tests catch a renamed facet.
- **Data quality** depends on each dealer: battery kWh is always empty, some
  dealers publish no equipment (flags then `null`), some put stock numbers in
  the version text, and WLTP is sometimes missing.
- **Duplicate heuristic** needs a VIN. It misses relistings where the km differ
  by more than the margin. Two different cars with consecutive VINs are only
  confused when they also share the km and the registration date.
- **Rate.** The server waits at least 1 s between requests. A search needs one
  call per 100 results, `get_car` needs one or two.

Downloaded content is treated as untrusted data. It is parsed as JSON and HTML
is reduced to text. Nothing from the API is executed.

## Contributing and releases

See [CONTRIBUTING.md](CONTRIBUTING.md) for the way of working (TDD/BDD, 100 %
coverage, commit style) and the release process. Changes are listed in
[CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
