Feature: Inspect one car
  As a buyer comparing used Volvos
  I want the full equipment, reservation status, dealer contact and warranty of one car
  So that I can check heat pump, tow hitch and 360° camera before I visit the dealer

  Background:
    Given the Volvo Selekt API with the test stock

  Scenario: Details by ad URL include equipment flags and dealer accessories
    When I ask for the car with VIN "YV12ZEL97RS065347" by its ad URL
    Then the heat pump flag is "true"
    And the 360° camera flag is "true"
    And the tow hitch flag is "als accessoire"
    And dealer accessories were available
    And the dealer e-mail is "selekt@example.be"
    And the warranty text mentions "Tot 2 jaar garantie"
    And the WLTP range is 475 km and the city range is 590 km

  Scenario: Details by id without asking for accessories
    When I ask for the car with VIN "YV12ZEL97RS065347" by its id without accessories
    Then the tow hitch flag is "false"
    And dealer accessories were not available

  Scenario: Details by reference UUID
    When I ask for the car with VIN "YV12ZEL99RS015601" by its reference
    Then the car model is "EX30"
    And the heat pump flag is "unknown"

  Scenario: Tow hitch named in the version text
    When I ask for the car with VIN "YV12ZEM19T2607936" by its id
    Then the tow hitch flag is "true"
    And the car is reserved since "2026-12-20"

  Scenario Outline: Unknown or invalid ids are refused
    When I ask for the car "<car_id>"
    Then the request fails with "<message>"

    Examples:
      | car_id                                                              | message            |
      | not an id                                                           | Onbekend id-formaat |
      | 99999999-0000-4000-8000-000000000000                                | niet gevonden      |
      | https://selekt.volvocars.be/nl-BE/store/all/vehicles/1unknownHASH5  | niet gevonden      |
