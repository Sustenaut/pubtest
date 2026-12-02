Feature: Cassettes written by hand
  A GitHub fact the test org can't hold is answered by a cassette written by hand:
  "source": "written" in its recorded, where a recorded one has its consumer and
  integrations release, and on each call a "cites" line saying where the answer is from (a
  GitHub docs URL, or behaviour observed and when). No recording overwrites or deletes one:
  a recording replays it. `pubtest cassettes --written` lists the scenarios they answer,
  which are unproven against GitHub.

  Background:
    Given a scratch directory
    And a file "pubrules.json" holding:
      """
      {"pubtest": {"cassettes": "cassettes"}}
      """
    And a file "cassettes/demo/forked.json" holding:
      """
      {"format": "integrations.cassette/1", "scenario": "demo.feature: Forked",
       "current": {"recorded": {"source": "written"}, "volatile": {},
                   "calls": [{"kind": "http", "plugin": "github.repo-ops", "operation": "settings-read",
                              "cites": "https://docs.github.com/en/rest/repos/forks, 2026-12-02",
                              "request": {"method": "GET", "url": "https://api.github.com/repos/o/r", "body": null},
                              "response": {"status": 200, "headers": {}, "body": {"json": {"fork": true}}}}]}}
      """
    And a file "cassettes/demo/read.json" holding:
      """
      {"format": "integrations.cassette/1", "scenario": "demo.feature: Read",
       "current": {"recorded": {"integrations": "0.21.1", "consumer": "x@1"}, "volatile": {}, "calls": []}}
      """

  Scenario: The written cassettes are listed, each with what it cites; the recorded ones are not
    When I list the written cassettes
    Then the result is:
      """
      {"code": 0, "lines": ["demo.feature: Forked: 1 call written by hand, citing https://docs.github.com/en/rest/repos/forks, 2026-12-02"],
       "problems": ""}
      """

  Scenario: A written answer that cites nothing fails the listing, naming it
    Given a file "cassettes/demo/bare.json" holding:
      """
      {"format": "integrations.cassette/1", "scenario": "demo.feature: Bare",
       "current": {"recorded": {"source": "written"}, "volatile": {},
                   "calls": [{"kind": "http", "plugin": "github.repo-ops", "operation": "settings-read",
                              "request": {"method": "GET", "url": "https://api.github.com/repos/o/r", "body": null},
                              "response": {"status": 404, "headers": {}, "body": null}}]}}
      """
    When I list the written cassettes
    Then the result's "code" is "1"
    And the result's "problems" includes "bare.json is written by hand, and its call 0 cite nothing"
