Feature: What the plugin gives a suite besides the steps
  Carried over from pubkit's plugin.feature when the plugin moved here: a
  failing step shows the run, cleanups run in reverse even when a scenario
  fails, feature tags are markers, and a program under test never comes from
  PATH. Each runs a small suite of its own through pytester.

  Scenario: A check that does not hold fails the scenario, showing the run
    Given a suite whose feature reads:
      """
      Feature: echo
        Scenario: wrong text
          When I run "echo hello"
          Then it prints "goodbye"
      """
    When the suite runs
    Then 1 scenario fails
    And the report shows "stdout: 'hello"

  Scenario: Cleanups run in reverse, even when the scenario fails
    Given a suite whose feature reads:
      """
      Feature: cleanup
        Scenario: fails after registering cleanups
          Given cleanups "first" and "second"
          Then it fails anyway
      """
    When the suite runs
    Then 1 scenario fails
    And the cleanups ran as "second,first"

  Scenario: Feature tags are markers, so strict markers and selection work
    Given a suite whose feature reads:
      """
      Feature: tagged
        @browser
        Scenario: slow
          When I run "true"
          Then it succeeds

        Scenario: fast
          When I run "true"
          Then it succeeds
      """
    When the suite runs with "-m" "not browser"
    Then 1 scenario passes
    And 1 scenario is deselected

  Scenario: Two scenarios with one title stop the suite, as pytest-bdd would run only the last
    Given a suite whose feature reads:
      """
      Feature: twins
        Rule: one
          Scenario Outline: <what> holds
            When I run "false"
            Then it succeeds
            Examples:
              | what |
              | this |

        Rule: another
          Scenario: alone
            When I run "true"
            Then it succeeds

          Scenario Outline: <what> holds
            When I run "true"
            Then it succeeds
            Examples:
              | what |
              | that |
      """
    When the suite runs
    Then the suite does not start, saying:
      """
      inner.feature: 2 scenarios are titled '<what> holds' (lines 3, 15), and pytest-bdd runs only the last: give each its own title
      """

  Scenario: A title that stands in a doc string too is no second scenario
    Given a suite whose feature reads:
      """
      Feature: quoted
        Scenario: once
          Given a file "a.feature" holding:
            ```
            Scenario: once
            ```
          When I run "true"
          Then it succeeds
      """
    When the suite runs
    Then 1 scenario passes

  Scenario: A program under test with no BIN_DIR variable fails clearly instead of testing PATH
    Given a suite whose feature reads:
      """
      Feature: binary
        Scenario: resolve
          Given the program under test is "tool"
          When I run "tool"
          Then it succeeds
      """
    When the suite runs
    Then 1 scenario fails
    And the report shows "TOOL_BIN_DIR is not set"

  Scenario: Only the scenarios PUBTEST_ONLY names run, an outline's rows each by its number
    Given the environment sets "PUBTEST_ONLY" to "["inner.feature: first", "inner.feature: row <n> #2"]"
    And a suite whose feature reads:
      """
      Feature: chosen
        Scenario: first
          When I run "true"
          Then it succeeds

        Scenario: second
          When I run "true"
          Then it succeeds

        Scenario Outline: row <n>
          When I run "echo <n>"
          Then it prints "<n>"

          Examples:
            | n   |
            | one |
            | two |
      """
    When the suite runs
    Then 2 scenarios pass
    And 2 scenarios are deselected

  Scenario: A scenario that calls nothing needs no cassette to say it wrote nothing
    Given a suite whose feature reads:
      """
      Feature: quiet
        Scenario: refuses before any call
          When I run "true"
          Then the "github" integration wrote nothing
      """
    When the suite runs with cassettes on and none recorded
    Then 1 scenario passes

  Scenario: While recording, a program a hand-written cassette answers for replays it, never records over it
    Given a suite whose feature reads:
      """
      Feature: written
        Scenario: what the test org can't hold
          When I run "printenv INTEGRATIONS_MODE"
          Then it prints "replay"
      """
    When the suite records with a hand-written cassette for "inner/what-the-test-org-can-t-hold.json"
    Then 1 scenario passes
    And the hand-written cassette is as it was

  Scenario: While recording, a scenario whose suite's before-step hook fails is not recorded and says it failed
    Given a suite whose feature reads:
      """
      Feature: worlds
        Scenario: a world that can't be built
          When I run "true"
      """
    And its conftest fails every When before it runs
    When the suite records with a recorded cassette for "inner/a-world-that-can-t-be-built.json"
    Then 1 scenario fails
    And the recorded cassette is as it was
    And the results say "inner: a world that can't be built" failed

