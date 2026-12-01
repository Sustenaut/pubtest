Feature: The suite's own support code, in Node
  Node gives no step's code, so pubtest record --changed takes a change to
  any of the suite's support code as a change to every scenario's steps.

  Background:
    Given a scratch directory
    And a file "lib/code.js" holding "code"

  Scenario: Test code is support code at any depth, and a steps file anywhere
    Given a file "test/suite.js" holding "1"
    And a file "app/test/github-calls.js" holding "2"
    And a file "app/features/support.ts" holding "3"
    And a file "worker/site.steps.js" holding "4"
    And a file "tools/upload-steps.mjs" holding "5"
    And a file "support/steps.cjs" holding "6"
    And a file "worker/footsteps.js" holding "not support code"
    And a file "app/test/notes.md" holding "not code"
    When I list the suite's support files
    Then the result is:
      """
      ["app/features/support.ts", "app/test/github-calls.js", "support/steps.cjs", "test/suite.js", "tools/upload-steps.mjs", "worker/site.steps.js"]
      """

  Scenario: What cucumber.json's profiles import or require is support code
    Given a file "cucumber.json" holding:
      """
      {"default": {"import": ["support/*.mjs", "./setup/**/*.js", "kit"]},
       "other": {"require": ["hooks/{a,b}.cjs"]}}
      """
    And a file "support/world.mjs" holding "1"
    And a file "setup/a/b/deep.js" holding "2"
    And a file "setup/top.js" holding "3"
    And a file "kit/all.js" holding "4"
    And a file "hooks/b.cjs" holding "5"
    And a file "hooks/c.cjs" holding "not support code"
    And a file "support/sub/world.mjs" holding "not support code"
    When I list the suite's support files
    Then the result is:
      """
      ["hooks/b.cjs", "kit/all.js", "setup/a/b/deep.js", "setup/top.js", "support/world.mjs"]
      """

  Scenario: Installed packages, dot directories and what git ignores are not support code
    Given a git repository
    And a file ".gitignore" holding "build/"
    And a file "build/test/made.js" holding "not support code"
    And a file "node_modules/x/test/installed.js" holding "not support code"
    And a file ".venv/test/installed.js" holding "not support code"
    And a file "app/test/new.js" holding "untracked, and support code"
    When I list the suite's support files
    Then the result is:
      """
      ["app/test/new.js"]
      """

  Scenario Outline: A change to <file> is a change to every scenario's steps: <changed>
    Given a file "worker/site.steps.js" holding "before"
    When "<file>" changes, and I look whether the suite's support code did
    Then the result is "<changed>"

    Examples:
      | file                 | changed |
      | worker/site.steps.js | true    |
      | lib/code.js          | false   |
