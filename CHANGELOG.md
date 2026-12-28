# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-12-28

### Added
- `search_cars`: search the Volvo Selekt Belgium stock by model, fuel, price,
  first registration, km, and coordinates or postcode with a radius. It returns
  the derived EX30 type, WLTP, dealer, town, distance and a `tow_hitch_hint`.
- `get_car`: full equipment with flags for heat pump, tow hitch (`true`,
  `"als accessoire"`, `"voorbereiding"`) and 360° camera, plus reservation status,
  dealer contact, Car-Pass link and the Volvo Selekt warranty terms.
- Duplicate detection for cars listed at several sites, with
  `duplicate_signals` and `duplicate_confidence`.
- Guest token handling with automatic refresh and clear Codeweavers error messages.
- Recovery of the store reference from the storefront page when the API stops
  recognising it.
- Throttle of at least 1 s between requests.
- Live contract tests for the token flow, the search facets and the
  store-reference recovery.
- BDD scenarios for both tools, and a 100 % line and branch coverage gate.
- MIT license, contributing guide and a tag-driven release workflow.

[Unreleased]: https://github.com/gjoris/volvo-selekt-mcp/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/gjoris/volvo-selekt-mcp/releases/tag/v1.0.0
