Feature: Recording a branch, from any checkout of its repository
  `pubtest record-branch BRANCH` fetches the branch into a detached worktree in
  the checkout's git directory, installs it there, records with the branch's own
  pubtest, checks the recordings, asks, and pushes them to the data repository.

  Background:
    Given a scratch directory
    And the secret "canary-7f3e"
    And the repository "Sustenaut/thing", whose branch "feat/x" records with Node
    And the token "canary-7f3e" in the checkout's .env
    And the recording makes "f/one.json"
    And the program under test is "pubtest"

  Rule: It records, and pushes what it is told to

    Scenario: The recording gets the recorder's GitHub credentials, never this machine's
      Given the environment sets "GH_TOKEN" to "ghp_thismachine"
      And the environment sets "GITHUB_TOKEN" to "ghp_thismachine"
      And the environment sets "GITHUB_TEST_RECORDER_TOKEN" to "ghs_recorder"
      When I run "pubtest record-branch feat/x" with the input:
        """
        n
        """
      Then the suite was given the recorder's token "ghs_recorder" and no other of GitHub's

    Scenario: A first recording, pushed
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And it prints "Sustenaut/thing at feat/x: "
      And it prints "recording, says the suite"
      And it prints "1 cassettes; 1 new not committed"
      And it prints "Next: run the failed jobs of feat/x's pull request again"
      And "npm" was run with "ci --ignore-scripts --no-audit --no-fund"
      And "gh" was run with "repo create Sustenaut/thing-data --private --clone --description "The recorded answers thing's tests replay""
      And the suite ran "node_modules/.bin/pubtest record --all" in a worktree of "feat/x", with the token "canary-7f3e"
      And GitHub has the recording "f/one.json"
      And only its owner can read ".git/pubtest/record.log", which holds "recording, says the suite"
      And the checkout is as it was
      And no secret appears in what it produced

    Scenario Outline: Anything but y keeps them here, and says how to push them
      When I run "pubtest record-branch feat/x" with the input:
        """
        <answer>
        """
      Then it succeeds
      And it prints "Not pushed."
      And it prints a line matching "  git -C */thing-data add -A && git -C */thing-data commit -q -F */message.txt && git -C */thing-data push -q origin HEAD"
      And GitHub has no recording "f/one.json"
      And the data repository has "integrations/cassettes/f/one.json"
      And the checkout is as it was

      Examples:
        | answer |
        | n      |
        | yes    |
        |        |

    Scenario: No answer at all is no
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And it prints "Not pushed."
      And GitHub has no recording "f/one.json"

    Scenario: A checkout that is detached, behind and dirty does not matter
      Given the checkout is detached, behind and has changes of its own
      When I run "pubtest record-branch feat/x" with the input:
        """
        Y
        """
      Then it succeeds
      And GitHub has the recording "f/one.json"
      And the checkout is as it was

    Scenario: Run in a worktree, the data repository is still the main checkout's neighbour
      Given it is run in a worktree of the checkout
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And the suite ran "node_modules/.bin/pubtest record --all" in a worktree of "feat/x", with the token "canary-7f3e"
      And the checkout is as it was

    Scenario: Run in a directory of the checkout
      Given it is run in "docs" of the checkout
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And the checkout is as it was

    Scenario: Only some scenarios
      When I run "pubtest record-branch feat/x --scenario 'f.feature: one' --scenario 'f.feature: two'"
      Then it succeeds
      And the suite ran "node_modules/.bin/pubtest record f.feature: one f.feature: two" in a worktree of "feat/x", with the token "canary-7f3e"

    Scenario Outline: A Python suite is installed as its repository does
      Given the branch "py" records with <suite>
      When I run "pubtest record-branch py"
      Then it succeeds
      And it prints "<says>"
      And the suite ran ".venv/bin/pubtest record --all" in a worktree of "py", with the token "canary-7f3e"
      And the checkout is as it was

      Examples:
        | suite             | says                                |
        | Python            | == .venv, from tests/requirements.lock |
        | Python, with make | == make venv                        |

    Scenario: Both suites record
      Given the branch "feat/x" has the file "tests/requirements.lock" holding:
        """
        pubint @ https://example.org/i.whl \
            --hash=sha256:0
        pubtestrules==0.4.2 \
            --hash=sha256:0
        """
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And the suite ran 2 times
      And the suite ran ".venv/bin/pubtest record --all" in a worktree of "feat/x", with the token "canary-7f3e"

    Scenario: The old name of integrations' package is not a suite that records
      Given the branch "feat/x" has the file "tests/requirements.lock" holding:
        """
        integrations==0.19.0
        pubtestrules==0.4.2
        """
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And the suite ran 1 times

    Scenario: A scenario of the Node suite's is none of the Python suite's
      Given the branch "feat/x" has the file "tests/requirements.lock" holding:
        """
        pubint @ https://example.org/i.whl
        pubtestrules==0.4.2
        """
      And the Python suite has none of the scenarios
      When I run "pubtest record-branch feat/x --scenario 'f.feature: one'"
      Then it succeeds
      And the suite ran 2 times

    Scenario: A Python suite with no scenarios of its own leaves the Node suite's recordings to push
      Given the branch "feat/x" has the file "tests/requirements.lock" holding:
        """
        pubint @ https://example.org/i.whl
        pubtestrules==0.4.2
        """
      And the Python suite has none of the scenarios
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And the suite ran 2 times
      And it prints "== python: no scenarios of its own, so nothing to record"
      And GitHub has the recording "f/one.json"

    Scenario: A Python suite alone that has no scenarios is a failed recording
      Given the branch "feat/x" has the file "pubrules.json" holding:
        """
        {"ci": {"language": "python"}, "pubtest": {"cassettes": true}}
        """
      And the branch "feat/x" has the file "tests/requirements.lock" holding:
        """
        pubint==1
        pubtestrules==1
        """
      And the Python suite has none of the scenarios
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "the recording failed (exit 5); nothing was pushed"
      And GitHub has no recording "f/one.json"

    Scenario Outline: The language pubrules.json names is the one that records, as pubtest record does
      Given the branch "feat/x" has the file "pubrules.json" holding:
        """
        {"ci": {"language": "<language>"}, "pubtest": {"cassettes": true}}
        """
      And the branch "feat/x" has the file "tests/requirements.lock" holding:
        """
        pubint==1
        pubtestrules==1
        """
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And the suite ran 1 times
      And the suite ran "<program> record --all" in a worktree of "feat/x", with the token "canary-7f3e"

      Examples:
        | language | program                  |
        | python   | .venv/bin/pubtest        |
        | node     | node_modules/.bin/pubtest |

    Scenario Outline: Where the token is read
      Given the checkout has no .env
      And a file "../elsewhere.env" holding "BWS_ACCESS_TOKEN=canary-7f3e"
      And <given>
      When I run "pubtest record-branch feat/x <flags>"
      Then it succeeds
      And the suite ran "node_modules/.bin/pubtest record --all" in a worktree of "feat/x", with the token "canary-7f3e"
      And no secret appears in what it produced

      Examples:
        | given                                                         | flags                     |
        | the environment sets "X" to "x"                               | --env ../elsewhere.env |
        | the environment sets "PUBTEST_ENV" to "../elsewhere.env"   |                           |
        | the environment sets "Y" to "y" | --env ~/checkouts/elsewhere.env |
        | the environment names the token "canary-7f3e"                 |                           |

    Scenario: With no token anywhere, it asks for it in the terminal, unseen
      Given the checkout has no .env
      When I run "pubtest record-branch feat/x" in a terminal, typing "canary-7f3e" for the token and "n" to the push
      Then it succeeds
      And it prints "Bitwarden access token (BWS_ACCESS_TOKEN; hidden, and not kept): "
      And the suite ran "node_modules/.bin/pubtest record --all" in a worktree of "feat/x", with the token "canary-7f3e"
      And no secret appears in what it produced

  Rule: The data repository

    Scenario: GitHub's is cloned when there is none here
      Given the data repository is on GitHub, on "main", with "f/old.json"
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And it prints "Sustenaut/thing-data exists: cloning it"
      And "gh" was not run with arguments matching "repo create *"
      And GitHub has the recording "f/old.json"
      And GitHub has the recording "f/one.json"

    Scenario Outline: One on <branch>, <checked out>
      Given the data repository is on GitHub, on "<branch>", with "f/old.json"
      And the data repository is checked out <checked out>
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And GitHub has the recording "f/one.json" on "<branch>"

      Examples:
        | branch | checked out |
        | main   | beside it   |
        | master | beside it   |
        | master | detached    |

    Scenario Outline: What was accepted meanwhile is the baseline
      Given the data repository is on GitHub, on "main", with "f/old.json"
      And the data repository is checked out <checked out>
      And the recording "f/newer.json" was accepted meanwhile
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And it prints "3 cassettes; 1 new not committed"
      And GitHub has the recording "f/newer.json"
      And GitHub has the recording "f/one.json"

      Examples:
        | checked out |
        | beside it   |
        | detached    |

    Scenario: Recordings never accepted are set aside
      Given the data repository is on GitHub, on "main", with "f/old.json"
      And the data repository is checked out beside it
      And the data repository has the uncommitted recording "f/stale.json"
      And the data repository has the uncommitted recording "f/old.json"
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And it prints "Setting aside recordings of an earlier run"
      And the data repository's stash holds "integrations/cassettes/f/stale.json"
      And the data repository does not have "integrations/cassettes/f/stale.json"
      And GitHub has no recording "f/stale.json"
      And GitHub has the recording "f/one.json"

    Scenario: The same recording again is nothing new
      Given the data repository is on GitHub, on "main", with "f/old.json"
      And the recording makes nothing
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And it prints "Nothing new to push"
      And it does not print "Push these recordings?"

    Scenario: Run twice, the first one's recording not pushed
      Given the data repository is on GitHub, on "main", with "f/old.json"
      And the data repository is checked out beside it
      When I run "pubtest record-branch feat/x"
      And I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And it prints "1 new not committed"
      And the data repository's stash holds "integrations/cassettes/f/one.json"
      And GitHub has the recording "f/one.json"

    Scenario: One whose commits went another way than GitHub's
      Given the data repository is on GitHub, on "main", with "f/old.json"
      And the data repository is checked out beside it
      And the data repository has the unpushed commit of "x.json", harmlessly holding a PGP signature
      And the recording "f/newer.json" was accepted meanwhile
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "have gone different ways"
      And the suite was not run

    Scenario Outline: A data repository that can't be used
      Given <given>
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "<says>"
      And the suite was not run
      And the checkout is as it was

      Examples:
        | given                                                  | says                                          |
        | the data repository is the checkout of "Sustenaut/b"   | is a checkout of something other than         |
        | a directory where the data repository would be         | thing-data is not a git repository            |
        | GitHub can't be asked                                  | can't ask GitHub about Sustenaut/thing-data   |
        | gh may not create repositories                         | Sustenaut/thing-data could not be made        |

    Scenario: One that is empty
      Given the data repository is the checkout of "Sustenaut/thing-data"
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And GitHub has the recording "f/one.json"

    Scenario: One that GitHub does not have
      Given the data repository is on GitHub, on "main", with "f/old.json"
      And the data repository is checked out beside it
      And GitHub has the data repository no more
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "Sustenaut/thing-data is not on GitHub"
      And the suite was not run

    Scenario: A public data repository is not recorded into
      Given the data repository is on GitHub, on "main", with "f/old.json"
      And the data repository on GitHub is public
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "Sustenaut/thing-data is not private"
      And the suite was not run

  Rule: Scenarios that fail are left out, and recorded on their own once fixed

    Scenario: Those that passed are pushed, in one commit naming the branch's
      Given the scenario "f.feature: two" fails, though the recording makes "f/two.json"
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then the exit code is 1
      And it prints "== 2 scenarios failed, so they were not recorded:"
      And it prints "  f.feature: two"
      And it prints "  f.feature: three"
      And it prints "2 cassettes; 1 new not committed"
      And it prints "  new: integrations/cassettes/f/one.json"
      And stderr mentions "2 scenarios failed (above): once fixed, record them with `pubtest record-branch feat/x --failed`"
      And GitHub has the recording "f/one.json"
      And GitHub has no recording "f/two.json"
      And the last recording on GitHub says:
        """
        Record thing at feat/x COMMIT

        Asked for: every scenario.

        Failed, so not recorded (2):
        - f.feature: two
        - f.feature: three
        """
      And the checkout is as it was

    Scenario: Not pushed, it says how, leaving out the failed ones
      Given the scenario "f.feature: two" fails, though the recording makes "f/two.json"
      When I run "pubtest record-branch feat/x" with the input:
        """
        n
        """
      Then the exit code is 1
      And it prints "Not pushed."
      And it prints a line matching "  git -C */thing-data add -A --pathspec-from-file=*/passed.txt && git -C */thing-data commit -q -F */message.txt && git -C */thing-data push -q origin HEAD"
      And GitHub has no recording "f/one.json"

    Scenario: --failed records only those, and then forgets them
      Given the scenario "f.feature: two" fails, though the recording makes "f/two.json"
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      And the scenarios pass now, the recording making "f/two.json"
      And a fix of them is pushed to "feat/x"
      And I run "pubtest record-branch feat/x --failed" with the input:
        """
        y
        """
      Then it succeeds
      And the suite ran "node_modules/.bin/pubtest record f.feature: two f.feature: three" in a worktree of "feat/x", with the token "canary-7f3e"
      And it prints a line matching "== They failed at *; feat/x is at * now. The cassettes that passed then stay, and CI replays all of them at *"
      And it prints "== No scenario is named 'f.feature: three' now: renamed? Record it by its new name with --scenario"
      And GitHub has the recording "f/two.json"
      And the last recording on GitHub says:
        """
        Record thing at feat/x COMMIT

        Asked for: 2 scenarios.
        - f.feature: two
        - f.feature: three
        """
      When I run "pubtest record-branch feat/x --failed"
      Then the exit code is 1
      And stderr mentions "no run of feat/x here has failed scenarios to record again"

    Scenario: Recording one of them leaves the other for --failed
      Given the scenario "f.feature: two" fails, though the recording makes "f/two.json"
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      And the scenarios pass now, the recording making "f/two.json"
      And I run "pubtest record-branch feat/x --scenario 'f.feature: two'" with the input:
        """
        y
        """
      Then it succeeds
      And it prints "Still to record, from an earlier run: 1 scenario (`pubtest record-branch feat/x --failed`)"
      When I run "pubtest record-branch feat/x --failed"
      Then it succeeds
      And the suite ran "node_modules/.bin/pubtest record f.feature: three" in a worktree of "feat/x", with the token "canary-7f3e"

    Scenario: Another branch's failures are kept apart
      Given the scenario "f.feature: two" fails, though the recording makes "f/two.json"
      And the branch "feat/y" records with Node
      When I run "pubtest record-branch feat/x"
      And I run "pubtest record-branch feat/y"
      And the scenarios pass now, the recording making "f/two.json"
      And I run "pubtest record-branch feat/x --failed"
      Then it succeeds
      And it does not print "== They failed at"
      And the suite ran "node_modules/.bin/pubtest record f.feature: two f.feature: three" in a worktree of "feat/x", with the token "canary-7f3e"

    Scenario: --failed for a branch with no failed run here
      When I run "pubtest record-branch feat/x --failed"
      Then the exit code is 1
      And stderr mentions "no run of feat/x here has failed scenarios to record again: name them with --scenario, or record it all"
      And the suite was not run

    Scenario: A suite that fails when no scenario says it failed pushes nothing
      Given the recording fails with 1, and no scenario says it failed
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then the exit code is 1
      And stderr mentions "the recording failed (exit 1), and no scenario said it did; nothing was pushed"
      And GitHub has no recording "f/one.json"

  Rule: A dry run records and pushes nothing

    Scenario: What a recording would do
      When I run "pubtest record-branch feat/x --dry-run"
      Then it succeeds
      And it prints "Would record every scenario of feat/x, check the recordings, and ask before pushing them"
      And it prints "Would first clone"
      And the suite was not run
      And GitHub has no recording "f/one.json"

    Scenario: With --no-input it records nothing either, since it would have to ask
      When I run "pubtest record-branch feat/x --no-input"
      Then the exit code is 77
      And stderr mentions "record-branch always asks before it pushes, so it can't run with --no-input"
      And the suite was not run

    Scenario: A dry run asks nothing, so it takes --no-input
      When I run "pubtest record-branch feat/x --no-input --dry-run"
      Then it succeeds
      And it prints "Would record every scenario of feat/x"

  Rule: A failed or stopped recording pushes nothing

    Scenario Outline: A recording that fails says its exit status, and keeps its output
      Given the recording <fails>
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then the exit code is 1
      And stderr mentions "the recording failed (exit <code>); nothing was pushed"
      And GitHub has no recording "f/one.json"
      And only its owner can read ".git/pubtest/record.log", which holds "<log>"
      And the checkout is as it was

      Examples:
        | fails                          | code | log                       |
        | fails with 7, saying "no such" | 7    | no such                   |
        | is ended by signal 15          | 143  | recording, says the suite |

    Scenario Outline: <signal> stops the suite, which cleans up, and removes the worktree
      Given the recording goes on until it is stopped
      When "pubtest record-branch feat/x" is sent <signal> while it records
      Then the exit code is <code>
      And the suite cleaned up
      And stderr mentions "stopped."
      And GitHub has no recording "f/one.json"
      And the checkout is as it was

      Examples:
        | signal  | code |
        | SIGINT  | 130  |
        | SIGTERM | 143  |
        | SIGHUP  | 129  |

    Scenario: A suite that will not stop is killed by a second Ctrl-C
      Given the recording goes on until it is stopped
      And the recording will not stop
      When "pubtest record-branch feat/x" is sent SIGINT twice while it records
      Then the exit code is 130
      And the checkout is as it was

    Scenario Outline: What a killed run left is removed
      Given a killed run left <what> of "feat/x"
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And the suite ran "node_modules/.bin/pubtest record --all" in a worktree of "feat/x", with the token "canary-7f3e"
      And the checkout is as it was

      Examples:
        | what                       |
        | its worktree               |
        | a file                     |

    Scenario: The record of a worktree whose directory is gone
      Given a killed run left the record of its worktree of "feat/x"
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And the suite ran 1 times

    Scenario Outline: One run at a time
      Given a run of it is going on
      When I run "pubtest record-branch <args>"
      Then the exit code is 1
      And stderr mentions "another pubtest record-branch is running"
      And the suite was not run

      Examples:
        | args        |
        | feat/x      |
        | --push-only |

  Rule: What it needs, it says

    Scenario Outline: Refused before anything is installed
      Given <given>
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "<says>"
      And "npm" was not run
      And the suite was not run
      And the checkout is as it was
      And no secret appears in what it produced

      Examples:
        | given                                              | says                                        |
        | gh is not signed in                                | gh is not signed in: run gh auth login      |
        | the checkout has no .env                           | it holds the Bitwarden token                |
        | the checkout's .env says "OTHER=canary-7f3e"       | has no line BWS_ACCESS_TOKEN=...            |
        | git does not ignore the checkout's .env            | a secret there could be committed           |
        | the branch "feat/x" has no "with-secrets"          | the branch has no ./with-secrets            |
        | the branch "feat/x" has no "package.json"          | no suite here records                       |
        | the branch "feat/x" has no "package-lock.json"     | no suite here records                       |
        | the branch "feat/x" has no "pubrules.json"         | does not keep cassettes in a data repository |

    Scenario Outline: A pubrules.json that keeps no cassettes in a data repository
      Given the branch "feat/x" has the file "pubrules.json" holding:
        """
        <config>
        """
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "does not keep cassettes in a data repository"
      And the suite was not run

      Examples:
        | config                                  |
        | {"pubtest": {"cassettes": "cassettes"}} |
        | {"kind": "utility"}                     |
        | []                                      |
        | not JSON                                |

    Scenario Outline: A tool that is not installed
      Given git itself is installed
      And only stand-ins are installed
      And "<tool>" is not installed
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "<tool> is not installed, or not on PATH"

      Examples:
        | tool |
        | git  |
        | gh   |
        | uv   |
        | bws  |

    Scenario Outline: An install that fails
      Given the install <how>
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "<says>"
      And the suite was not run
      And "gh" was not run with arguments matching "repo create *"
      And the checkout is as it was

      Examples:
        | how               | says                                                    |
        | fails             | npm ci failed (exit 3); nothing was recorded or pushed  |
        | leaves no pubtest | the install left no node_modules/.bin/pubtest           |

    Scenario: A branch origin does not have
      When I run "pubtest record-branch no/such"
      Then the exit code is 1
      And stderr mentions "Sustenaut/thing has no branch no/such"
      And the checkout is as it was

    Scenario: An origin that can't be reached
      Given origin can't be reached
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "can't list the branches of Sustenaut/thing"
      And the suite was not run

    Scenario Outline: A .env that is in neither the home directory nor the checkout
      Given a .env outside the home directory, at "<at>", with the token "canary-7f3e"
      And "../linked.env" is a link to "<at>"
      When I run "pubtest record-branch feat/x --env <env>"
      Then the exit code is 1
      And stderr mentions "is in neither your home directory nor"
      And "npm" was not run
      And the suite was not run
      And no secret appears in what it produced

      Examples:
        | at                            | env                           |
        | ../../../outside.env          | ../../../outside.env          |
        | ../../../outside.env          | ../linked.env                 |
        | ../../../scratch-2/.env       | ../../../scratch-2/.env       |

    Scenario Outline: A PUBTEST_ENV or a .env that leads out of both
      Given the checkout has no .env
      And a .env outside the home directory, at "../../../outside.env", with the token "canary-7f3e"
      And <given>
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "is in neither your home directory nor"
      And the suite was not run

      Examples:
        | given                                                          |
        | the environment sets "PUBTEST_ENV" to "../../../outside.env"   |
        | ".env" is a link to "../../../outside.env"                     |

    Scenario: A directory is no .env
      When I run "pubtest record-branch feat/x --env .."
      Then the exit code is 1
      And stderr mentions "there is no file"

    Scenario: The checkout's own .env, wherever the home directory is
      Given the home directory is elsewhere
      When I run "pubtest record-branch feat/x"
      Then it succeeds
      And the suite ran "node_modules/.bin/pubtest record --all" in a worktree of "feat/x", with the token "canary-7f3e"

    Scenario: Outside a repository
      Given it is run outside any repository
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "is not in a git checkout"

    Scenario Outline: An origin that is not GitHub's
      Given the checkout's origin is "<url>"
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "origin is not a github.com repository"

      Examples:
        | url                                          |
        | https://example.org/Sustenaut/thing          |
        | https://github.com.example.org/Sustenaut/thing |
        | https://github.com/Sustenaut/..              |
        | https://github.com/-o/thing                  |

    Scenario Outline: Arguments it does not take
      When I run "pubtest record-branch <args>"
      Then the exit code is 2
      And stderr mentions "<says>"
      And "gh" was not run
      And the suite was not run

      Examples:
        | args                              | says                        |
        |                                   | say which BRANCH to record  |
        | -x                                | unrecognized arguments: -x  |
        | -- --upload-pack=x                | BRANCH is not a branch's name |
        | a..b                              | BRANCH is not a branch's name |
        | 'a b'                             | BRANCH is not a branch's name |
        | a:b                               | BRANCH is not a branch's name |
        | a@{1}                             | BRANCH is not a branch's name |
        | /a                                | BRANCH is not a branch's name |
        | a//b                              | BRANCH is not a branch's name |
        | a/-b                              | BRANCH is not a branch's name |
        | a/.b                              | BRANCH is not a branch's name |
        | a.lock/b                          | BRANCH is not a branch's name |
        | a.                                | BRANCH is not a branch's name |
        | 'a;b'                             | BRANCH is not a branch's name |
        | 'a$b'                             | BRANCH is not a branch's name |
        | a~1                               | BRANCH is not a branch's name |
        | +a                                | BRANCH is not a branch's name |
        | a/                                | BRANCH is not a branch's name |
        | a.lock                            | BRANCH is not a branch's name |
        | feat/x --scenario=--all           | --scenario takes             |
        | feat/x --scenario=-h              | --scenario takes             |
        | feat/x --scenario ' --all'        | --scenario takes             |
        | feat/x --scenario ''              | --scenario takes             |
        | feat/x --yes                      | a person says whether these recordings are pushed |
        | --push-only --env x               | --push-only records nothing  |
        | --push-only --scenario x          | --push-only records nothing  |
        | --push-only --failed              | --push-only records nothing  |
        | feat/x --failed --scenario x      | --failed records the scenarios the last run failed |

  Rule: A recording that holds what it must not is not pushed

    Scenario Outline: <what> is refused
      Given the recording holds <what>
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then the exit code is 1
      And stderr mentions "integrations/cassettes/f/one.json: <where>: <kind>"
      And stderr mentions "nothing was pushed"
      And the value it found is not shown
      And it does not print "Push these recordings?"
      And GitHub has no recording "f/one.json"

      Examples:
        | what                                        | where                                                | kind                     |
        | the test org's name                         | $.current.calls[0].response.body.it                  | the test org's name      |
        | the test org's name, escaped                | $.current.calls[0].response.body.it                  | the test org's name      |
        | the test org's name in a line of text       | $.current.calls[0].response.body.it                  | the test org's name      |
        | the test org's name as a key                | $.current.calls[0].response.body.it.<key>            | the test org's name      |
        | the test org's name under a doubled key     | $.a                                                  | the test org's name      |
        | a test repository's name                    | $.current.calls[0].response.body.it                  | a test repository's name |
        | a test repository's name with _ for -       | $.current.calls[0].response.body.it.<key>            | a test repository's name |
        | a private key                               | $.current.calls[0].response.body.it                  | a private key            |
        | a private key in base64                     | $.current.calls[0].response.body.it (base64)         | a private key            |
        | a private key in base64 for URLs, unpadded  | $.current.calls[0].response.body.it (base64)         | a private key            |
        | a GitHub token                              | $.current.calls[0].response.body.it                  | a GitHub token           |
        | a GitHub token of the newer kind            | $.current.calls[0].response.body.it                  | a GitHub token           |
        | a GitHub token in JSON in base64            | $.current.calls[0].response.body.it (base64) (JSON) $.list[0].token | a GitHub token |
        | a JWT                                       | $.current.calls[0].response.body.it                  | a JWT                    |
        | an Authorization header                     | $.current.headers.Authorization                      | an Authorization value   |
        | a list of Authorization headers             | $.current.headers.authorization                      | an Authorization value   |
        | an Authorization header as a pair           | $.current.headers[1][1]                              | an Authorization value   |
        | an Authorization header as a name and value | $.headers[0].value                                   | an Authorization value   |
        | an Authorization header in text             | $.current.calls[0].response.body.it                  | an Authorization value   |
        | a token in a download_url | $.current.calls[0].response.body.json[0].download_url | a credential in a URL |
        | an access_token, second in a query | $.current.calls[0].response.body.it | a credential in a URL |
        | a sig in a query | $.current.calls[0].response.body.it | a credential in a URL |
        | a signature in a query | $.current.calls[0].response.body.it | a credential in a URL |
        | a jwt in a query | $.current.calls[0].response.body.it | a credential in a URL |
        | a signed X-Amz URL | $.current.calls[0].response.body.it | a credential in a URL |
        | a token in an escaped URL | $.current.calls[0].response.body.it | a credential in a URL |
        | a token in a URL in a page | $.current.calls[0].response.body.it | a credential in a URL |
        | a token in a URL after a placeholder | $.current.calls[0].response.body.it | a credential in a URL |
        | a token in a URL in base64 | $.current.calls[0].response.body.it (base64) | a credential in a URL |
        | what is not JSON                            | line 2                                               | a GitHub token           |
        | a temp_clone_token                          | $.current.calls[0].response.body.it.temp_clone_token | a temp_clone_token       |

    Scenario Outline: <what> is pushed
      Given the recording harmlessly holds <what>
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And GitHub has the recording "f/one.json"

      Examples:
        | what                                      |
        | a PGP signature                           |
        | a PGP signature in base64                 |
        | the all-zero stand-in                     |
        | a temp_clone_token as a placeholder, or null |
        | the recorder bot's login                  |
        | a dropped Authorization                   |
        | placeholders in URLs' queries              |
        | a word that only starts as the org's name |
        | text that only looks like base64 or JSON  |

    Scenario: The test org is the one integrations records in
      Given the environment sets "INTEGRATIONS_TEST_ORG" to "sustenaut-test"
      And the recording harmlessly holds the recorder bot's login
      When I run "pubtest record-branch feat/x" with the input:
        """
        y
        """
      Then it succeeds
      And GitHub has the recording "f/one.json"

    Scenario: Another test org's name is refused
      Given the environment sets "INTEGRATIONS_TEST_ORG" to "fine"
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "the test org's name"

    Scenario: A recording's name is checked, and not shown
      Given the recording makes "f/rec-thing-1.json"
      When I run "pubtest record-branch feat/x"
      Then the exit code is 1
      And stderr mentions "integrations/cassettes/f/<name>: its name: a test repository's name"
      And stderr does not mention "rec-thing-1.json"

  Rule: --push-only records nothing

    Background:
      Given the data repository is on GitHub, on "main", with "f/old.json"

    Scenario: What is recorded is checked and pushed
      Given the data repository is checked out beside it
      And the data repository has the uncommitted recording "f/one.json"
      And the data repository has the uncommitted recording "f/old.json"
      When I run "pubtest record-branch --push-only" with the input:
        """
        y
        """
      Then it succeeds
      And it prints "2 cassettes; 1 new, 1 changed not committed"
      And GitHub has the recording "f/one.json"
      And "gh" was not run
      And "npm" was not run
      And the suite was not run
      And the checkout is as it was

    Scenario Outline: What to run again: the default branch has no pull request
      Given the data repository is checked out beside it
      And the data repository has the uncommitted recording "f/one.json"
      When I run "pubtest record-branch --push-only <branch>" with the input:
        """
        y
        """
      Then it succeeds
      And it prints "<next>"

      Examples:
        | branch | next                                                       |
        | main   | Next: run main's latest workflow run again                 |
        | feat/x | Next: run the failed jobs of feat/x's pull request again   |

    Scenario: Nothing new
      Given the data repository is checked out beside it
      When I run "pubtest record-branch --push-only"
      Then it succeeds
      And it prints "Nothing new to push"

    Scenario: No data repository here
      When I run "pubtest record-branch --push-only"
      Then the exit code is 1
      And stderr mentions "there is no recording to push"

    Scenario: A push GitHub refuses, tried again
      Given the data repository is checked out beside it
      And the data repository has the uncommitted recording "f/one.json"
      And GitHub refuses a push to the data repository
      When I run "pubtest record-branch --push-only" with the input:
        """
        y
        """
      Then the exit code is 1
      And stderr mentions "git push failed"
      When I run "pubtest record-branch --push-only"
      Then it succeeds
      And it prints "no file not committed; 1 commits not pushed"
      And it prints "Push these recordings?"

    Scenario: An unpushed commit is checked, though a later one took it back
      Given the data repository is checked out beside it
      And the data repository has the unpushed commit of "x.json", holding a GitHub token
      When I run "pubtest record-branch --push-only" with the input:
        """
        y
        """
      Then the exit code is 1
      And stderr mentions "x.json: $.current.calls[0].response.body.it: a GitHub token"
      And the value it found is not shown

    Scenario: A link's target is what git would push
      Given the data repository is checked out beside it
      And "l" is a link to "/home/SustenautTest" in the data repository
      When I run "pubtest record-branch --push-only"
      Then the exit code is 1
      And stderr mentions "l: line 1: the test org's name"

    Scenario: A repository inside it is not a recording
      Given the data repository is checked out beside it
      And a repository of its own inside the data repository
      When I run "pubtest record-branch --push-only"
      Then the exit code is 1
      And stderr mentions "nested/ in"
      And stderr mentions "is not a file"
