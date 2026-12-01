Feature: The programs a scenario runs, shimmed
  The parts of the record/replay harness that need no integrations: which programs get a
  shim, the directories made for one scenario, and what a recording's gh and git are given.
  The harness itself runs in integrations' suite.

  Background:
    Given a scratch directory

  Scenario: The programs of the plugins integrations.json uses get a shim
    Given a file "integrations.json" holding:
      """
      {"version": 2, "uses": [{"plugin": "a.one", "paths": ["x"]}, {"plugin": "c.three", "paths": []}]}
      """
    When I list the declared programs of gh by "a.one", git by "b.two", ssh by "c.three" and k3s by "c.three"
    Then the result is:
      """
      ["gh", "k3s", "ssh"]
      """

  Scenario Outline: A repository that declares nothing gets none: <what>
    Given a file "integrations.json" holding:
      """
      <text>
      """
    When I list the declared programs of gh by "a.one", git by "b.two", ssh by "c.three" and k3s by "c.three"
    Then the result is empty

    Examples:
      | what          | text          |
      | no uses       | {}            |
      | not JSON      | {             |
      | another shape | {"uses": [1]} |

  Scenario: A repository with no integrations.json gets none
    When I list the declared programs of gh by "a.one", git by "b.two", ssh by "c.three" and k3s by "c.three"
    Then the result is empty

  Scenario: Two scenarios' directories are apart, and this user's alone whatever the umask
    When I make the directories of two scenarios with the umask 0
    Then the result is:
      """
      {"modes": ["700", "700"], "apart": true}
      """

  Scenario: The shims of a scenario are integrations-shim under each program's name
    When I link the shims of "gh" and "git"
    Then the result is:
      """
      {"names": ["gh", "git"], "each is": ["integrations-shim"], "can be run": true}
      """

  Scenario: A program taken off PATH leaves every other one there
    Given a file "one/gh" holding "#!/bin/sh"
    And the file "one/gh" is executable
    And a file "one/other" holding "#!/bin/sh"
    And the file "one/other" is executable
    And a file "two/third" holding "#!/bin/sh"
    And the file "two/third" is executable
    When I take "gh" off the path of "one" and "two"
    Then the result's "gh" is "null"
    And the result's "other" is "other"
    And the result's "third" is "two/third"

  Scenario: A recording's gh has the recorder's token and nothing of this machine's
    Given the environment sets "GITHUB_TOKEN" to "ghp_thismachine"
    And the environment sets "GH_TOKEN" to "ghp_thismachine"
    When I make a recording's environment with the token "ghs_recorder"
    Then the result's "GH_TOKEN" is "ghs_recorder"
    And the result's "GITHUB_TOKEN" is "unset"
    And the result's "GH_ENTERPRISE_TOKEN" is "unset"
    And the result's "GH_CONFIG_DIR holds" is "0"

  Scenario: With no recorder credentials, gh is signed in to nothing
    Given the environment sets "GH_TOKEN" to "ghp_thismachine"
    When I make a recording's environment with no token
    Then the result's "GH_TOKEN" is "unset"

  Scenario Outline: A recording's git gives the token to https://github.com alone: <url>
    When git asks a recording's environment for the password of "<url>"
    Then the result is "<password>"

    Examples:
      | url                      | password     |
      | https://github.com/o/r   | ghs_recorder |
      | https://example.org/o/r  | none         |
      | http://github.com/o/r    | none         |

  Scenario Outline: A recording's git takes no remote but https or a directory: <url>
    When git lists the remote "<url>" in a recording's environment
    Then the result includes "<says>"

    Examples:
      | url                       | says                        |
      | ssh://git@github.com/o/r  | transport 'ssh' not allowed |
      | git://github.com/o/r      | transport 'git' not allowed |

  Scenario: The configuration git is given already stays
    Given the environment sets "GIT_CONFIG_COUNT" to "1"
    And the environment sets "GIT_CONFIG_KEY_0" to "user.name"
    And the environment sets "GIT_CONFIG_VALUE_0" to "kept"
    When git asks a recording's environment for its "user.name"
    Then the result is "kept"
