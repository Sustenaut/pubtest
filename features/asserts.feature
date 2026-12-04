Feature: What a scenario's code asked an integration, and the names it says while recording
  pubtest counts a scenario's calls from its cassette (made.py, made.js): recording, what
  it and its programs recorded; replaying, the recorded calls they used. The steps that read
  it are the integration steps' (GRAMMAR.md); these scenarios give the counting cassette
  calls directly. While recording, the scenario's names are the test org's in what it runs,
  writes and sets, and the scenario's again in what it reads back (names.py, names.js).

  Background:
    Given the scenario's recorded calls are:
      """
      [{"kind": "http", "plugin": "github.edit-pr", "operation": "open-pr",
        "request": {"method": "POST", "url": "https://api.github.com/repos/o/r/dispatches?x=1", "body": {"json": {"ref": "main", "inputs": {"a": "1"}}}}},
       {"kind": "http", "plugin": "github.edit-pr", "operation": "read",
        "request": {"method": "GET", "url": "https://api.github.com/repos/o/r", "body": null}},
       {"kind": "http", "plugin": "github.repo-ops", "operation": "test-assert",
        "request": {"method": "GET", "url": "https://api.github.com/repos/o/r/actions/variables/A", "body": null}},
       {"kind": "program", "plugin": "github.repo-ops", "operation": "settings-write",
        "request": {"argv": ["gh", "api", "-X", "PUT", "repos/o/r/topics", "-f", "names=a", "-F", "n=2"], "input": null}},
       {"kind": "program", "plugin": "github.repo-ops", "operation": "settings-write",
        "request": {"argv": ["gh", "api", "--input", "labels.json", "repos/o/r/labels"], "input": null}},
       {"kind": "program", "plugin": "github.repo-ops", "operation": "repo-read",
        "request": {"argv": ["gh", "repo", "view"], "input": null}},
       {"kind": "http", "plugin": "slack.post", "operation": "post",
        "request": {"method": "POST", "url": "https://slack.com/api/chat.postMessage",
                    "headers": {"Content-Type": "application/x-www-form-urlencoded"}, "body": {"text": "a=1"}}}]
      """

  Scenario Outline: A request is counted by its method and its path, without the query: <request>
    When I count the calls to "<name>" that were "<request>"
    Then the result is "<count>"

    Examples:
      | name                | request                           | count |
      | github              | POST /repos/o/r/dispatches        | 1     |
      | github.edit-pr      | GET /repos/o/r                    | 1     |
      | github              | GET /repos/o/r/actions/variables/A | 0     |
      | github.repo-ops     | PUT /repos/o/*/topics             | 1     |
      | github              | GET /repos/*                      | 1     |
      | github              | POST /repos/o/r/labels            | 1     |
      | github              | GET /repos/o/r/labels             | 0     |
      | github              | POST repos/o/r/dispatches         | 1     |
      | github.repo-ops     | PUT repos/o/*/topics              | 1     |

  Scenario: A request asked with a query is refused
    When I count the calls to "github" that were "POST /repos/o/r/dispatches?x=1"
    Then it is refused, saying "the path without its query"

  Scenario: A call's body, as JSON, and a gh api run's fields as one
    When I read the body of the call to "github" that was "PUT /repos/o/r/topics"
    Then the result is:
      """
      ["json", {"names": "a", "n": 2}]
      """

  Scenario: A form body says so
    When I read the body of the call to "slack" that was "POST /api/chat.postMessage"
    Then the result is:
      """
      ["form", "a=1"]
      """

  Scenario: What an integration wrote: every call other than a GET or HEAD
    When I ask what the calls to "github" wrote
    Then the result is:
      """
      ["POST /repos/o/r/dispatches", "PUT /repos/o/r/topics", "POST /repos/o/r/labels"]
      """

  Scenario: A program run that declares no method is refused when writes are counted, naming its operation
    When I ask what the calls to "github", with no program's method declared, wrote
    Then it is refused, saying "github.repo-ops's repo-read (gh repo view) declares no HTTP method"

  Scenario Outline: While recording, the scenario's names are the test org's: <where>
    When I map "<text>" as <where>, the names being o/r for "SustenautTest/rec-x-1"
    Then the result is "<mapped>"

    Examples:
      | where              | text                          | mapped                                             |
      | a run's argument   | repos/o/r/dispatches          | repos/SustenautTest/rec-x-1/dispatches             |
      | a run's argument   | o                             | SustenautTest                                      |
      | a written file     | r and o/r                     | r and SustenautTest/rec-x-1                        |
      | what is read back  | SustenautTest/rec-x-1 rec-x-1 | o/r r                                              |

  Scenario: In a JSON file written while recording, a repository's bare name is the test org's where it is a whole string or key
    When I read back as JSON the file written while recording, the names being o/r for "SustenautTest/rec-x-1":
      """
      {"repo":"r","r":1,"x":"o/r","about":"r is a repo"}
      """
    Then the result is:
      """
      {"repo": "rec-x-1", "rec-x-1": 1, "x": "SustenautTest/rec-x-1", "about": "r is a repo"}
      """

  Scenario: A JSON file written while recording keeps its every other byte: its spacing, its order, its escapes
    When I map the file written while recording, the names being o/r for "SustenautTest/rec-x-1":
      """
      {
        "kind" :   "utility",
        "repos": [ "r",  "other" ],
        "r":     {"note": "say \"r\" here"}
      }
      """
    Then the result is:
      """
      {
        "kind" :   "utility",
        "repos": [ "rec-x-1",  "other" ],
        "rec-x-1":     {"note": "say \"r\" here"}
      }
      """

  Scenario: A run whose arguments hold a repository's bare name is refused, naming it
    When I check the arguments "deploy r --to o/r", the names being o/r for "SustenautTest/rec-x-1"
    Then the result is "r"
