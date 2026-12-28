Feature: Search the Volvo Selekt stock
  As someone looking for a used electric Volvo near Berlaar
  I want to search the official Volvo Selekt stock with filters and a radius
  So that I only see relevant cars, closest first, without counting the same car twice

  Background:
    Given the Volvo Selekt API with the test stock

  Scenario: Electric Volvos within 50 km of Berlaar, closest first
    When I search electric cars within 50 km of latitude 51.12 and longitude 4.66
    Then I get 6 cars
    And the cars are sorted by distance
    And every car has a distance of at most 50 km
    And the first car is at "Vermant Selekt Center" in "Mechelen"
    And the first car has an ad URL on selekt.volvocars.be

  Scenario: EX30 type is derived from the version text or the WLTP range
    When I search model "EX30" within 50 km of latitude 51.12 and longitude 4.66
    Then the car with VIN "YV12ZEL99RS015601" is an EX30 "extended_range" based on "versietekst"
    And the car with VIN "YV12ZEM19T2607936" is an EX30 "single_motor" based on "WLTP"

  Scenario: The same car at two Vermant sites is flagged once
    When I search model "EX30" within 50 km of latitude 51.12 and longitude 4.66
    Then the car with VIN "YV12ZEL93RS050580" is a duplicate of the car with VIN "YV12ZEL93RS050585" with confidence "hoog"
    And the result reports 1 likely duplicate

  Scenario: Duplicates can be hidden
    When I search model "EX30" within 50 km of latitude 51.12 and longitude 4.66 hiding duplicates
    Then no car has VIN "YV12ZEL93RS050580"
    And the result reports 1 likely duplicate

  Scenario: A postcode is turned into coordinates
    When I search electric cars within 20 km of postcode "2590"
    Then the location is resolved to "2590 Berlaar, België"
    And I get 2 cars

  Scenario: Filters on price, km and first registration
    When I search electric cars with price between 32000 and 40000, at most 30000 km and registered from 2024
    Then every car costs between 32000 and 40000 euro
    And every car has at most 30000 km
    And every car was first registered in 2024 or later

  Scenario Outline: The server re-checks bounds the API ignores
    Given the API ignores the "<facet>" filter
    When I search electric cars with <bound>
    Then every car has <check>
    And the API reported more matches than were returned

    Examples:
      | facet                 | bound                      | check                        |
      | MileagesBelow         | at most 20000 km           | at most 20000 km             |
      | OnTheRoadPriceBelow   | a price of at most 34000   | a price of at most 34000     |
      | OnTheRoadPriceAbove   | a price of at least 34000  | a price of at least 34000    |
      | RegistrationYearAbove | a registration from 2025   | a registration from 2025     |
      | Distance              | a radius of 20 km          | a distance of at most 20 km  |

  Scenario: Without a location the cheapest cars come first
    When I search all fuels without a location
    Then the cars are sorted by price
    And no car has a distance
    And the result has no location

  Scenario: Results are fetched page by page
    Given the API returns 2 cars per page
    When I search all fuels without a location
    Then I get 8 cars
    And the API was asked for 4 pages

  Scenario: The number of results can be capped
    Given the API returns 2 cars per page
    When I search all fuels without a location, at most 3 results
    Then I get 3 cars
    And the API was asked for 2 pages

  Scenario: Reserved cars can be left out
    When I search model "EX30" without a location, leaving out reserved cars
    Then no car is reserved

  Scenario Outline: Other sort orders
    When I search all fuels without a location sorted by "<sort>"
    Then the cars are sorted by "<field>" "<direction>"

    Examples:
      | sort        | field      | direction  |
      | price_desc  | price_eur  | descending |
      | mileage_asc | mileage_km | ascending  |

  Scenario Outline: Invalid location input is refused
    When I search with <input>
    Then the search fails with "<message>"

    Examples:
      | input                         | message                |
      | only a latitude               | zowel latitude als     |
      | a radius but no location      | radius_km vereist      |
      | the unknown postcode "9999"   | niet gevonden          |

  Scenario: An empty answer from the API
    When I search model "XC90" without a location
    Then I get 0 cars
    And the API reported 0 matches
