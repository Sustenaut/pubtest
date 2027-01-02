Feature: Links from a recorded run, without coverage
  A suite run with `-p pubtest.record` notes, for each test, which of the
  package's functions it started, and nothing else: sys.monitoring tells the
  recorder once where a function starts, and is then quiet there until the next
  test. `pubtest links --data coverage/record` reads what it left and writes
  the same links a traced run gives, far sooner.

  Background:
    Given a copy of the package "linked", its suite recorded and linked

  Rule: A recorded run links each test to the functions it started, as a traced run does

    Scenario: The links are those a traced run gives
      When I compare the copy's links with those of a traced run
      Then the result is "the same"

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

    Scenario: A test with no feature is shown by its module
      When I run pubtest "explain names:plain"
      Then the result is:
        """
        linked.names:plain
        tests/steps/test_names.py (pytest)
          test_plain
        """

    Scenario: A test that ran on recorded answers names them
      Given the copy records again, replaying the recorded answers:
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

    Scenario: A function is noted once for each test, and only in a test
      When a recorder notes a test that starts one of the package's functions twice, and a generator
      Then the result is "[2, 6]"

    Scenario: A new run links only what it recorded itself
      Given the copy is recorded and linked again
      And "tests/steps/test_names.py" is removed from the copy
      And the copy is recorded and linked again
      When I run pubtest "explain names:plain"
      Then the result includes "no test runs it"

  Rule: What the recorder cannot tell is refused, never guessed

    Scenario: Record files of another format are refused
      Given the copy's record files say they are format 0
      When I link what the copy recorded
      Then the result includes "is not pubtest.record format 1: run the suite again"

    Scenario: A record that names no test is refused
      Given the copy's record files are gone
      When I link what the copy recorded
      Then the result includes "names no test: run the suite with -p pubtest.record"

    Scenario: The recorder needs a sys.monitoring tool of its own
      When the recorder starts while sys.monitoring's tools 3 and 4 are taken
      Then it is refused, saying "sys.monitoring has no tool id free"
