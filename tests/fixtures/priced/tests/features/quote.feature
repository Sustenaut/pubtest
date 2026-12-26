Feature: Quotes

  Background:
    Given the program under test is "quote"

  @rule:tariff.food
  Rule: Food is taxed at the lower rate

    Scenario: A loaf of bread
      When I run "quote food 10"
      Then it prints "10.9"

  Rule: Everything else is taxed at the full rate

    Scenario Outline: A tool
      When I run "quote tool <net>"
      Then it prints "<gross>"

      Examples:
        | net | gross |
        | 10  | 12.4  |
        | 20  | 24.8  |

  Scenario: The rate itself
    When I run "quote --rate food"
    Then it prints "9% on food"

  Scenario: The shop is open
    When the shop opens
    Then it is open until it is killed
