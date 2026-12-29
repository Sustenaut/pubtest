Feature: Breaking the code to see whether the tests notice
  `pubtest break` makes small breakages in a copy of the source tree, one at a
  time, and runs the tests linked to the function each is in. What no test
  catches is a guard no test proves.

  Background:
    Given a copy of the package "linked", its suite traced and linked

  Rule: A module's breakages are tried against the tests linked to them

    Scenario: A breakage a test catches
      When I run pubtest "break linked.rates:rate"
      Then the result is "1 of 1 breakages caught"

    Scenario: A breakage no test catches is shown, and is no failure
      Given "src/linked/prices.py" has "euro\"" replaced by "euro\" if net >= 0 else None" in the copy
      And the copy's suite is linked again
      When I run pubtest "break prices:label"
      Then the result is:
        """
        0 of 1 breakages caught
        missed:
          src/linked/prices.py:13: net >= 0  ->  (net > 0)
        """

    Scenario: One in a function no test runs says so
      Given "src/linked/rates.py" has "return \"no test runs this\"" replaced by "return not FOOD" in the copy
      And the copy's suite is linked again
      When I run pubtest "break rates:forgotten"
      Then the result includes "src/linked/rates.py:23: not FOOD  ->  (FOOD)  (no test runs it)"

    Scenario Outline: <what> is broken too
      Given "src/linked/prices.py" has "<old>" replaced by "<new>" in the copy
      And the copy's suite is linked again
      When I run pubtest "break prices:label"
      Then the result includes "<said>"

      Examples:
        | what           | old                    | new                                         | said                                    |
        | Each condition | return f               | return 0 if net == 3 or net == 4 else f     | net == 3 or net == 4  ->  (net == 3)    |
        | A type's check | return f               | return 0 if isinstance(net, str) else f     | 1 of 1 breakages caught                 |
        | A refusal      | assert Kinds().named() | if net == 3: raise ValueError               | raise ValueError  ->  pass              |

    Scenario: No more are tried than asked for
      Given "src/linked/prices.py" has "return f\"{net} euro\"" replaced by "return f\"{net} euro\" if net > 1 and net > 2 else 0" in the copy
      And the copy's suite is linked again
      When I run pubtest "break prices:label --limit 1"
      Then the result includes "of 1 breakages caught (of 4 possible)"

    Scenario: A breakage that never ends is caught
      Given "src/linked/prices.py" has "return f\"{net} euro\"" replaced by "return f\"{net} euro\" if net else any(iter(int, 1))" in the copy
      And the copy's suite is linked again
      And a broken copy has 3 seconds to answer
      When I run pubtest "break prices:label"
      Then the result is "1 of 1 breakages caught, 1 by the time limit"

    Scenario: The source tree itself is never edited
      When I run pubtest "break rates"
      And I run pubtest "tests"
      Then the result includes "nothing changed since the links were made"

  Rule: What would say nothing is refused, or left out

    Scenario: A test that fails on any edit catches nothing
      Given "src/linked/prices.py" has "euro\"" replaced by "euro\" if net >= 0 else None" in the copy
      And the copy has a test that prices.py is as it was recorded
      And the copy's suite is linked again
      When I run pubtest "break prices:label"
      Then the result includes "0 of 1 breakages caught"
      And the result includes "left out, since any edit fails them:"
      And the result includes "steps/test_recorded.py::test_recorded"

    Scenario: A breakage whose every test fails on any edit says so
      Given "src/linked/rates.py" has "return \"no test runs this\"" replaced by "return not FOOD" in the copy
      And the copy has a test of rates:forgotten that rates.py is as it was recorded
      And the copy's suite is linked again
      When I run pubtest "break rates:forgotten"
      Then the result includes "not FOOD  ->  (FOOD)  (any edit fails its tests)"

    Scenario: A module folder named coverage is part of the copy
      Given the copy's package has a folder "coverage" that prices.py imports
      And the copy's suite is linked again
      When I run pubtest "break rates:rate"
      Then the result is "1 of 1 breakages caught"

    Scenario: Whoever asks for help is told the broken code runs
      When I run pubtest "break --help"
      Then the result includes "Run it where"

    Scenario: Links older than the code
      Given "src/linked/rates.py" has "0.24" replaced by "0.25" in the copy
      When I run pubtest "break rates"
      Then the result includes "linked.rates changed since the links were made"
      And the result includes "exit 1"

    Scenario: Tests that fail unbroken
      Given "tests/steps/test_prices.py" has "== wanted" replaced by "!= wanted" in the copy
      When I run pubtest "break rates:rate"
      Then the result includes "the tests don't pass on an unbroken copy"

    Scenario: Tests that load another copy of the package
      Given the copy's tests load the package from where it was first traced
      When I run pubtest "break rates:rate"
      Then the result includes "the tests pass without src/linked/rates.py: they load another copy of it"

    Scenario: A function that is not there
      When I run pubtest "break rates:nothing"
      Then the result includes "linked.rates has no function 'nothing'"

  Rule: A planned breakage must be caught by the tests of its rule

    Scenario: The rule's tests catch it
      Given the copy plans the breakage:
        | rule       | file                | find           | with           | why                           |
        | rates.food | src/linked/rates.py | kind == "food" | kind == "Food" | The name is compared as typed |
      When I run pubtest "break --planned"
      Then the result is "1 of 1 breakages caught"

    Scenario: Only another rule's tests catch it
      Given the copy plans the breakage:
        | rule       | file                | find | with | why                     |
        | rates.food | src/linked/rates.py | 0.24 | 0.25 | The full rate is raised |
      When I run pubtest "break --planned"
      Then the result is:
        """
        0 of 1 breakages caught
        missed:
          rates.food: The full rate is raised
        exit 1
        """

    Scenario: A suite that can't start catches nothing
      Given the copy plans the breakage:
        | rule       | file                 | find              | with               | why             |
        | rates.food | src/linked/prices.py | import rates      | import rats        | A name misspelt |
      When I run pubtest "break --planned"
      Then the result includes "0 of 1 breakages caught"

    Scenario: One that only runs out of time is not caught
      Given the copy plans the breakage:
        | rule       | file                | find           | with                                 | why             |
        | rates.food | src/linked/rates.py | kind == "food" | kind == "food" and any(iter(int, 1)) | It never ends   |
      And a broken copy has 3 seconds to answer
      When I run pubtest "break --planned"
      Then the result includes "rates.food: It never ends  (no test failed before the time limit)"
      And the result includes "exit 1"

    Scenario: A rule's test that lost its tag since the links were made
      Given the copy plans the breakage:
        | rule       | file                | find           | with           | why                           |
        | rates.food | src/linked/rates.py | kind == "food" | kind == "Food" | The name is compared as typed |
      And the copy's tag "@rule:rates.food" is now "@rule:rates.gone"
      When I run pubtest "break --planned"
      Then the result includes "changed since the links were made: trace the suite and run `pubtest links` again"
      And the result includes "exit 1"

    Scenario Outline: <what> is refused
      Given the copy plans the breakage:
        | rule   | file                | find   | with   | why |
        | <rule> | src/linked/<file>   | <find> | <with> | -   |
      When I run pubtest "break --planned"
      Then the result includes "tests/breaks.json breaks[0]: <said>"
      And the result includes "exit 1"

      Examples:
        | what                   | rule       | file     | find        | with | said                                  |
        | Code that moved on     | rates.food | rates.py | 0.19        | 0.2  | src/linked/rates.py has '0.19' 0 times |
        | Code found twice       | rates.food | rates.py | return      | -    | src/linked/rates.py has 'return' 4 times |
        | One that changes nothing | rates.food | rates.py | 0.24      | 0.24 | it changes nothing                    |
        | What is not Python     | rates.food | rates.py | 0.24        | )    | what it leaves is not Python          |
        | A rule no test is under | rates.gone | rates.py | 0.24       | 0.25 | no test stands under @rule:rates.gone |
        | A file that is not there | rates.food | rats.py | 0.24       | 0.25 | there is no src/linked/rats.py here   |

    Scenario: One that breaks a test
      Given the copy plans the breakage:
        | rule       | file                       | find      | with      | why |
        | rates.food | tests/steps/test_prices.py | == wanted | != wanted | -   |
      When I run pubtest "break --planned"
      Then the result includes "tests/steps/test_prices.py is one of the tests: break what they test"

    Scenario: With no breakage planned
      When I run pubtest "break --planned"
      Then the result includes "there is no tests/breaks.json"
