Feature: Which tests run which code
  A traced run of a suite (`-p pubtest.trace` under coverage) notes the test
  each line ran in. `pubtest links` turns that into links from each function to
  its tests. `pubtest explain` shows a module's, and `pubtest tests` names the
  ones an edit calls for.

  Background:
    Given a copy of the package "linked", its suite traced and linked

  Rule: A test is linked to every function it ran

    Scenario: A function's tests are shown by feature and by the rule they stand under
      When I run pubtest "explain linked.rates:rate"
      Then the result is:
        """
        linked.rates:rate
        tests/features/prices.feature
          Rule: Everything else is taxed at the full rate
            A tool (2)
          Rule: Food is taxed at the lower rate
            A loaf of bread
            The program prices food
        """

    Scenario: What a program ran is linked to the test that started it
      When I run pubtest "explain linked.__main__:main"
      Then the result is:
        """
        linked.__main__:main
        tests/features/prices.feature
          Rule: Food is taxed at the lower rate
            The program prices food
        """

    Scenario: A module shows what imports it and which functions no test runs
      When I run pubtest "explain linked.rates"
      Then the result includes "imported by: linked.__main__, linked.prices"
      And the result includes "functions no test runs: forgotten, known"
      And the result includes "A loaf of bread"

    Scenario: A test with no feature is shown by its module
      When I run pubtest "explain names:plain"
      Then the result is:
        """
        linked.names:plain
        tests/steps/test_names.py (pytest)
          test_plain
        """

    Scenario: A function no test runs says so
      When I run pubtest "explain linked.rates:forgotten"
      Then the result includes "no test runs it"

    Scenario: A rule's tags are kept with its tests, for the rule's id
      When I read the tags the copy's links give the rule "Food is taxed at the lower rate"
      Then the result is "['rule:rates.food']"

    Scenario: A test that ran on recorded answers names them, and never what they say
      Given the copy replays the recorded answers:
        | cassette                   | recorded                       |
        | prices/a-label             | {"at": "2026-12-02T10:00:00Z"} |
        | prices/a-loaf-of-bread     | {"source": "written"}          |
        | prices/a-tool/2            | {"at": "2026-11-30T09:00:00Z"} |
      When I read what the copy's links say each test replays
      Then the result is:
        """
        A label: prices/a-label.json, recorded 2026-12-02T10:00:00Z
        A loaf of bread: prices/a-loaf-of-bread.json, written
        A tool: prices/a-tool/2.json, recorded 2026-11-30T09:00:00Z
        """

    Scenario: A tag says whose answers a test ran on
      Given the copy's scenario "The program prices food" is tagged "@cassette:prices/a-label"
      And the copy's scenario "The program prices food" starts with the steps:
        """
        When this process asks crates.io for "itoa"
        """
      And the copy's scenario "A label" starts with the steps:
        """
        When this process asks crates.io for "itoa"
        """
      And the copy replays the recorded answers:
        | cassette       | recorded                       | crates |
        | prices/a-label | {"at": "2026-12-02T10:00:00Z"} | itoa   |
      When I read what the copy's links say each test replays
      Then the result is:
        """
        A label: prices/a-label.json, recorded 2026-12-02T10:00:00Z
        The program prices food: prices/a-label.json, recorded 2026-12-02T10:00:00Z
        """

    Scenario: A step says whose answers a test ran on
      Given the copy's scenario "The program prices food" starts with the steps:
        """
        Given the cassette of "A label"
        When this process asks crates.io for "itoa"
        """
      And the copy's scenario "A label" starts with the steps:
        """
        When a program asks crates.io for "itoa"
        """
      And the copy replays the recorded answers:
        | cassette       | recorded                       | crates |
        | prices/a-label | {"at": "2026-12-02T10:00:00Z"} | itoa   |
      When I read what the copy's links say each test replays
      Then the result is:
        """
        A label: prices/a-label.json, recorded 2026-12-02T10:00:00Z
        The program prices food: prices/a-label.json, recorded 2026-12-02T10:00:00Z
        """

    Scenario: A borrowed cassette that answers nothing is not named
      Given the copy's scenario "The program prices food" starts with the steps:
        """
        Given the cassette of "A label"
        """
      And the copy replays the recorded answers:
        | cassette       | recorded                       |
        | prices/a-label | {"at": "2026-12-02T10:00:00Z"} |
      When I read what the copy's links say each test replays
      Then the result is "A label: prices/a-label.json, recorded 2026-12-02T10:00:00Z"

    Scenario Outline: The faults that <who>'s calls met are named, and never what they say
      Given the copy's scenario "A label" starts with the steps:
        """
        Given the "crates-io" integration answers "GET /api/v1/crates/serde" with 404 and:
          \"\"\"
          {"secret": "text"}
          \"\"\"
        And the "crates-io.publish" integration can't be reached
        When <who> asks crates.io for "<crates>"
        """
      And the copy replays the recorded answers:
        | cassette | recorded |
      When I read what the copy's links say each test's calls met
      Then the result is "<met>"

      Examples:
        | who          | crates      | met                                     |
        | this process | serde       | A label: status 404 on crates-io        |
        | this process | itoa        | A label: no-answer on crates-io.publish |
        | a program    | serde       | A label: status 404 on crates-io        |
        | a program    | itoa        | A label: no-answer on crates-io.publish |

    Scenario: Two calls in a row that meet a fault each name both
      Given the copy's scenario "A label" starts with the steps:
        """
        Given the "crates-io" integration answers "GET /api/v1/crates/serde" with 404 and:
          \"\"\"
          {}
          \"\"\"
        And the "crates-io" integration answers "GET /api/v1/crates/itoa" with 410 and:
          \"\"\"
          {}
          \"\"\"
        When this process asks crates.io for "serde, itoa"
        """
      And the copy replays the recorded answers:
        | cassette | recorded |
      When I read what the copy's links say each test's calls met
      Then the result is "A label: status 404 on crates-io; status 410 on crates-io"

    Scenario: A fault that no call meets is not named
      Given the copy's scenario "A label" starts with the steps:
        """
        Given the "crates-io" integration answers "GET /api/v1/crates/misspelt" with 404 and:
          \"\"\"
          {}
          \"\"\"
        And the "github" integration can't be reached
        And the "crates-io.publish" integration answers with 503, then as recorded
        When this process asks crates.io for "serde"
        """
      And the copy replays the recorded answers:
        | cassette | recorded |
      When I read what the copy's links say each test's calls met
      Then the result is "A label: status 503 on crates-io.publish, first"

    Scenario: Links made where the answers were left behind are refused
      Given the copy replays the recorded answers:
        | cassette       | recorded                       |
        | prices/a-label | {"at": "2026-12-02T10:00:00Z"} |
      And the copy's "coverage/answers" is gone
      When I run pubtest "links"
      Then the result includes "the suite ran on recorded answers"
      And the result includes "exit "

    Scenario: What a test ran on is its last run's
      Given the copy replays the recorded answers:
        | cassette       | recorded                       |
        | prices/a-label | {"at": "2026-12-02T10:00:00Z"} |
      And the copy's suite runs again over what that run left, with the harness off
      When I read what the copy's links say each test replays
      Then the result is ""

    Scenario: The end of a module's name is enough where no other ends so
      When I run pubtest "explain rates:forgotten"
      Then the result includes "linked.rates:forgotten"

  Rule: An edit calls for the tests of what it changed

    Scenario: Nothing changed
      When I run pubtest "tests"
      Then the result includes "nothing changed since the links were made"

    Scenario Outline: <what> calls for its own tests
      Given "<path>" has "<old>" replaced by "<new>" in the copy
      When I run pubtest "tests --args"
      Then the result is "<tests>"

      Examples:
        | what                  | path                   | old   | new       | tests                                  |
        | A function            | src/linked/prices.py   | euro  | euros     | steps/test_prices.py::test_a_label     |
        | A method              | src/linked/kinds.py    | return fallback | return not fallback | steps/test_prices.py::test_a_label |
        | One defined in an except | src/linked/kinds.py | tools | toys      | steps/test_prices.py::test_a_label     |
        | A comment             | src/linked/prices.py   | , 2)  | , 2)  # c |                                        |
        | A feature             | tests/features/prices.feature | 24.8 | 24.80 | steps/test_prices.py                |
        | A module of steps     | tests/steps/test_prices.py | The fixture | A fixture | steps/test_prices.py           |

    Scenario: A function no test ran is named
      Given "src/linked/rates.py" has "no test runs this" replaced by "still none" in the copy
      When I run pubtest "tests"
      Then the result is:
        """
        changed:
          linked.rates:forgotten
        no test runs:
          linked.rates:forgotten
        """

    Scenario: A new function is named too
      Given "src/linked/prices.py" gains the line "def new(): return 1" in the copy
      When I run pubtest "tests"
      Then the result is:
        """
        changed:
          linked.prices (its own statements, or what it defines)
          linked.prices:new
        no test runs:
          linked.prices:new
        run:
          tests/features/prices.feature
            A label
            Rule: Everything else is taxed at the full rate
              A tool (2)
            Rule: Food is taxed at the lower rate
              A loaf of bread
              The program prices food
        """

  Rule: Code many tests share calls for the tests of every module that imports it

    Scenario Outline: <what> calls for the tests of the modules above it
      Given "src/linked/rates.py" has "<old>" replaced by "<new>" in the copy
      When I run pubtest "tests"
      Then the result includes "<changed>"
      And the result includes "A label"
      And the result includes "A tool (2)"

      Examples:
        | what                              | old           | new           | changed         |
        | A module's own statement          | _percent(9)   | _percent(10)  | linked.rates (its own |
        | A function a module calls on import | number / 100 | number / 1000 | linked.rates:_percent |
        | A cached function                 | return [      | return [*     | linked.rates:known |

    Scenario: What a package's own statements change calls for the tests of the modules in it
      Given "src/linked/__init__.py" gains the line "X = 1" in the copy
      When I run pubtest "tests"
      Then the result includes "  linked (its own statements"
      And the result includes "A label"
      And the result includes "A tool (2)"

  Rule: What no link covers calls for the whole suite

    Scenario Outline: <what> runs everything
      Given "<path>" gains the line "<line>" in the copy
      When I run pubtest "tests --args"
      Then the result is "."

      Examples:
        | what             | path                    | line        |
        | A new file       | tests/fixtures.txt      | 1           |
        | A file at the root | README.md             | More.       |
        | A workflow       | .github/ci.yml          | on: push    |
        | pyproject.toml   | pyproject.toml          | # a comment |

    Scenario: What a run leaves is not compared
      Given "coverage/notes.txt" gains the line "1" in the copy
      When I run pubtest "tests"
      Then the result includes "nothing changed since the links were made"

    Scenario: Nor is a file git ignores
      Given the copy is a git repository that ignores "src/linked/made.json"
      And "src/linked/made.json" gains the line "1" in the copy
      When I run pubtest "tests"
      Then the result includes "nothing changed since the links were made"

    Scenario Outline: A file git doesn't ignore is compared, <what>
      Given the copy is a git repository that ignores "made.json"
      And "<path>" gains the line "1" in the copy
      When I run pubtest "tests --args"
      Then the result is "."

      Examples:
        | what                       | path                  |
        | whatever its name          | src/linked/items.json |
        | in a directory named build | build/notes.txt       |

    Scenario: Nor is a committed file the project says is made from its code
      Given "pyproject.toml" gains the line "[tool.pubtest]" in the copy
      And "pyproject.toml" gains the line "derived = ["src/linked/items.json"]" in the copy
      And the copy is linked again
      And "src/linked/items.json" gains the line "1" in the copy
      When I run pubtest "tests"
      Then the result includes "nothing changed since the links were made"

    Scenario: A recorded answer in the data repository beside it runs everything
      Given "../linked-data/integrations/cassettes/prices/a-label.json" gains the line "{}" in the copy
      When I run pubtest "tests"
      Then the result includes "  ../linked-data/integrations/cassettes/prices/a-label.json"

    Scenario: The listing names it
      Given "tests/fixtures.txt" gains the line "1" in the copy
      When I run pubtest "tests"
      Then the result includes "run the whole suite: no link covers:"
      And the result includes "  tests/fixtures.txt"

    Scenario: A new module calls for the tests of the modules that import it
      Given "src/linked/extra.py" gains the line "X = 1" in the copy
      And "src/linked/rates.py" gains the line "from linked import extra" in the copy
      When I run pubtest "tests"
      Then the result includes "  linked.extra"
      And the result includes "A label"

    Scenario: A module that went calls for the tests that ran it
      Given "src/linked/__main__.py" is removed from the copy
      When I run pubtest "tests --args"
      Then the result is "steps/test_prices.py::test_the_program_prices_food"

  Rule: Without a traced run there is no answer, and never a wrong one

    Scenario Outline: <what> is refused
      Given "<file>" is removed from the copy
      When I run pubtest "<command>"
      Then the result includes "<said>"
      And the result includes "exit 1"

      Examples:
        | what             | file                | command | said                      |
        | No links         | coverage/links.json | tests   | trace the suite, then run |
        | No coverage data | coverage/.coverage  | links   | no coverage data at       |

    Scenario: Links of another format are refused
      Given "coverage/links.json" has "format" replaced by "shape" in the copy
      When I run pubtest "tests"
      Then the result includes "is not links format 1"

    Scenario: A run that was not traced is refused
      Given the copy's suite ran without the plugin
      When I run pubtest "links"
      Then the result includes "names no test"

    Scenario Outline: "<name>" is not there to explain
      When I run pubtest "explain <name>"
      Then the result includes "<said>"

      Examples:
        | name       | said                              |
        | nothing    | no module 'nothing'                    |
        | rates:gone | linked.rates has no function 'gone' |
        | linked.    | no module 'linked.'                    |

    Scenario: Nor is a module that went since
      Given "src/linked/__main__.py" is removed from the copy
      When I run pubtest "explain __main__"
      Then the result includes "linked.__main__ is gone since the links were made"

    Scenario Outline: The plugin refuses <what>
      When the plugin starts with <how>
      Then the result includes "<said>"

      Examples:
        | what                                  | how                       | said                     |
        | a run nothing measures                | no coverage               | nothing measures this run |
        | a core that tells one test of a line  | the core sysmon           | set COVERAGE_CORE=ctrace |

    Scenario: Programs coverage configures in a way the plugin cannot read are left out, with a warning
      Given coverage hands its programs the configuration "not base64 of JSON"
      When the plugin names a test to them
      Then the result includes "is not linked to it"

    Scenario Outline: The packages are those <named>
      Given "pyproject.toml" has "<old>" replaced by "<new>" in the copy
      When I run pubtest "explain rates:rate"
      Then the result includes "A loaf of bread"

      Examples:
        | named                                   | old                     | new                 |
        | in the directory coverage measures      | source_pkgs = ["linked"] | source = ["src"]   |
        | at the path coverage measures           | source_pkgs = ["linked"] | source = ["./src/linked/"] |
        | of the project's name, when nothing else says | source_pkgs = ["linked"] | # none       |

    Scenario: The packages are those pyproject.toml's own table names
      Given "pyproject.toml" gains the line "[tool.pubtest]" in the copy
      And "pyproject.toml" gains the line "packages = ["elsewhere"]" in the copy
      When I run pubtest "tests"
      Then the result includes "no Python package under"

    Scenario: A tree with no Python package is refused
      Given "pyproject.toml" has "linked" replaced by "elsewhere" in the copy
      And "pyproject.toml" has "linked" replaced by "elsewhere" in the copy
      When I run pubtest "tests"
      Then the result includes "no Python package under"
