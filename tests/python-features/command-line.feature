Feature: pubtest's command line
  It is built with pubcli, so it follows the rules every pub* program follows, and
  `pubtest --describe` says what each command takes, writes and is for.

  Background:
    Given a scratch directory
    And the program under test is "pubtest"

  Scenario: It follows pubcli's rules
    Given no variable holds a secret
    When I run "pubcli check --program pubtest=pubtest"
    Then it succeeds
    And stderr mentions "pubcli: pubtest follows the rules"

  Scenario Outline: What records is for a person, and what reads is for an LLM too
    When I run "pubtest --describe"
    Then the JSON it prints has "commands.<at>.name" equal to "<command>"
    And the JSON it prints has "commands.<at>.writes" equal to "<writes>"
    And the JSON it prints has "commands.<at>.for" equal to "<for>"

    Examples:
      | at | command       | writes | for               |
      | 0  | break         | false  | ["person", "llm"] |
      | 1  | cassettes     | false  | ["person", "llm"] |
      | 2  | explain       | false  | ["person", "llm"] |
      | 3  | links         | local  | ["person", "llm"] |
      | 4  | record        | remote | ["person"]        |
      | 5  | record-branch | remote | ["person"]        |
      | 6  | tests         | false  | ["person", "llm"] |

  Scenario: What break runs is said where an LLM reads it
    When I run "pubtest --describe"
    Then it prints "The broken code runs, with this shell's environment"

  Scenario: break says what it runs before it runs it
    When I run "pubtest break prices"
    Then stderr mentions "warning: the broken code runs with this shell's environment"

  Rule: record ends with one of pubcli's exit codes, whatever the suite ended with

    Background:
      Given a file "pubrules.json" holding:
        """
        {"ci": {"language": "python"}, "pubtest": {"cassettes": "cassettes"}}
        """

    Scenario Outline: <suite>
      Given a file "<file>" holding "<text>"
      When I run "pubtest record --all"
      Then the exit code is <code>
      And stderr mentions "<says>"

      Examples:
        | suite                          | file       | text                         | code | says                       |
        | A suite with no scenario       | notes.txt  | nothing                      | 66   | the suite ran no scenario  |
        | A suite that could not start   | pytest.ini | [pytest]\naddopts = --no-such | 78  | the suite did not run (exit 4) |

    Scenario: A suite with a failing test
      Given a file "test_it.py" holding "def test_it(): raise ValueError"
      When I run "pubtest record --all"
      Then the exit code is 1

    Scenario: A suite that passes
      Given a file "test_it.py" holding "def test_it(): pass"
      When I run "pubtest record --all"
      Then it succeeds

    Scenario Outline: A dry run says what it would record, and runs nothing
      Given a file "test_it.py" holding "def test_it(): raise ValueError"
      When I run "pubtest record <which> --dry-run"
      Then it succeeds
      And it prints "<says>"
      And the file "cassettes" does not exist

      Examples:
        | which               | says                          |
        | --all               | would record every scenario   |
        | 'f.feature: one'    | would record f.feature: one   |

    Scenario Outline: What it can't make sense of
      When I run "pubtest record <words>"
      Then the exit code is 2
      And stderr mentions "<says>"

      Examples:
        | words                     | says                                 |
        |                           | say which: --all, --changed          |
        | --all 'f.feature: one'    | --all and --changed take no scenarios |
        | --all --rename a b        | --rename moves one cassette          |

    Scenario: A cassette is moved to its scenario's new name
      Given a file "cassettes/f/one.json" holding:
        """
        {"scenario": "f.feature: one"}
        """
      When I run "pubtest record --rename 'f.feature: one' two --dry-run"
      Then it prints "would move f/one.json -> f/two.json"
      And the file "cassettes/f/one.json" exists
      When I run "pubtest record --rename 'f.feature: one' two"
      Then it prints "f/one.json -> f/two.json"
      And the file "cassettes/f/two.json" includes "f.feature: two"
      And the file "cassettes/f/one.json" does not exist

  Rule: A private data repository is created only once a person says so

    Background:
      Given a file "thing/pubrules.json" holding:
        """
        {"ci": {"language": "python"}, "pubtest": {"cassettes": true}}
        """

    Scenario Outline: <case>
      When I run "env -C thing pubtest record --all <flags>"
      Then the exit code is <code>
      And stderr mentions "<says>"
      And the file "thing-data" does not exist

      Examples:
        | case                         | flags                        | code | says                                            |
        | It isn't there               |                              | 1    | or run pubtest record again with --create-data-repo |
        | A dry run shows the command  | --create-data-repo --dry-run | 0    | would run: gh repo create OWNER/thing-data --private |
        | There is no terminal to ask  | --create-data-repo           | 77   | Create the private repository OWNER/thing-data? |
