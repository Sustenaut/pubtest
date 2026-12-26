Feature: Steps that search a Quint model
  A Quint model says what several people and programs may do, in any order.
  The search visits every state it can reach. Here a stand-in answers for
  Quint, with what Quint 0.35 prints; the models suites of pubrel and
  pubrules run the real one.

  Background:
    Given a suite whose feature searches the model "door"

  Scenario: A property that holds has no run that breaks it
    Given quint finds nothing that breaks "locked"
    When the model's suite looks for a run that breaks "locked", and expects none
    Then 1 scenario passes
    And quint was asked for "locked" of "door.qnt" under "today", with its home in the suite

  Scenario: A property that does not hold has one, and the steps it takes are read
    Given quint finds the run "open, knock, enter" that breaks "locked"
    When the model's suite looks for a run that breaks "locked", and expects one through "open, enter"
    Then 1 scenario passes

  Scenario Outline: A search that does not say what the scenario expects fails it
    Given quint <finds>
    When the model's suite looks for a run that breaks "locked", and expects <expected>
    Then 1 scenario fails
    And the report shows "<said>"

    Examples:
      | finds                                          | expected                 | said                      |
      | finds the run "open, enter" that breaks "locked" | none                     | this run breaks locked    |
      | finds nothing that breaks "locked"             | one through "open"       | no run breaks it          |
      | finds the run "open, enter" that breaks "locked" | one through "enter, open" | the run took open, enter  |
      | stops before it has searched every state       | none                     | the search did not finish |
      | cannot read the model                          | none                     | quint gave no answer      |

  Scenario: Every property that names a rule is searched
    Given the model has these properties:
      """
        // @rule:door.locked
        // Nobody enters a locked door.
        val locked = true
        // Broken on purpose, so it names no rule.
        val neverOpen = true
        // @rule:door.closes
        temporal closes = true
      """
    And quint finds nothing that breaks "locked"
    And quint finds nothing that breaks "closes"
    When the model's suite looks for a run that breaks a property that names a rule, and expects none
    Then 1 scenario passes
    And quint was asked for "locked" as an invariant and "closes" as a temporal property

  Scenario: A search that takes too long says so
    Given quint takes longer than a search may
    When the model's suite looks for a run that breaks "locked", and expects none
    Then 1 scenario fails
    And the report shows "the search of door.qnt for locked took more than"

  Scenario: One property that names a rule and does not hold is enough to fail
    Given the model has these properties:
      """
        // @rule:door.locked
        val locked = true
        // @rule:door.closes
        val closes = true
      """
    And quint finds nothing that breaks "locked"
    And quint finds the run "open" that breaks "closes"
    When the model's suite looks for a run that breaks a property that names a rule, and expects none
    Then 1 scenario fails
    And the report shows "this run breaks closes"

  Scenario Outline: A rule's id that no property stands under is refused
    Given the model has these properties:
      """
        <first>
        // @rule:door.locked

        val locked = true
      """
    When the model's suite looks for a run that breaks a property that names a rule, and expects none
    Then 1 scenario fails
    And the report shows "<said>"

    Examples:
      | first                                  | said                                                           |
      | val open = true                        | no property of door.qnt names a rule                           |
      | // @rule:door.open\n  val open = true  | door.qnt names a rule in a comment with no property right below |
