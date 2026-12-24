Feature: Prices

  Scenario: A label
    When I label 10
    Then it is 10 euro

  @rule:rates.food
  Rule: Food is taxed at the lower rate

    Scenario: A loaf of bread
      When I price 10 of "food"
      Then it is 10.9

    Scenario: The program prices food
      When I run the program
      Then it is 10.9

  Rule: Everything else is taxed at the full rate

    Scenario Outline: A tool
      When I price <net> of "tools"
      Then it is <gross>

      Examples:
        | net | gross |
        | 10  | 12.4  |
        | 20  | 24.8  |
