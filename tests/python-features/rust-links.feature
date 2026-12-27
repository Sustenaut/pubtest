Feature: Which tests run which Rust function
  A Rust workspace's programs are built with the compiler's own coverage, and a
  traced run of the suite (`-p pubtest.trace` with PUBTEST_PROFILES) gives each
  test a directory for the profiles of the programs it ran. `pubtest links`
  reads them, and the same commands then answer as for Python.

  Background:
    Given a copy of the Rust workspace "priced", its suite traced and linked

  Rule: A test is linked to every function its programs ran

    Scenario: A function's tests are shown by feature and by the rule they stand under
      When I run pubtest "explain quote.show:price"
      Then the result is:
        """
        quote.show:price
        tests/features/quote.feature
          Rule: Everything else is taxed at the full rate
            A tool (2)
          Rule: Food is taxed at the lower rate
            A loaf of bread
        """

    Scenario Outline: <what> is linked to the tests that ran it
      When I run pubtest "explain <name>"
      Then the result includes "<ran>"
      And the result does not include "<not>"

      Examples:
        | what                              | name                    | ran           | not             |
        | A function of another crate       | tariff:gross            | A tool (2)    | The rate itself |
        | A method                          | rates:Rate.of           | A loaf of bread | no test runs it |
        | One of a trait for a type         | rates:Rate.fmt          | The rate itself | A tool        |
        | A private function                | rates:lower             | A loaf of bread | A tool        |
        | One whose `pub` has its own line  | rates:full              | A tool (2)    | A loaf of bread |
        | One that shares its line          | rates:hundred           | A tool (2)    | The rate itself |
        | The other on that line            | rates:ten               | A tool (2)    | The rate itself |

    Scenario: A module shows what it uses, what uses it, and which functions no test runs
      When I run pubtest "explain tariff.rates"
      Then the result includes "imports: nothing here"
      And the result includes "imported by: quote, quote.show, tariff"
      And the result includes "functions no test runs: forgotten, percent"

    Scenario: A rule's tags are kept with its tests, for the rule's id
      When I read the tags the copy's links give the rule "Food is taxed at the lower rate"
      Then the result is "['rule:tariff.food']"

    Scenario: A test that ran on recorded answers names them
      Given the Rust copy replays the recorded answers:
        | cassette              | recorded                       |
        | quote/a-loaf-of-bread | {"at": "2026-12-02T10:00:00Z"} |
      When I read what the copy's links say each test replays
      Then the result is "A loaf of bread: quote/a-loaf-of-bread.json, recorded 2026-12-02T10:00:00Z"

  Rule: What a program ran before a signal ended it is linked when it writes its profile as it runs

    Scenario: A program that a test kills is linked to it
      When I run pubtest "explain quote.show:open"
      Then the result includes "The shop is open"

    Scenario: Without PUBTEST_PROFILES_LIVE it is not
      Given the copy's suite is traced again without PUBTEST_PROFILES_LIVE
      When I run pubtest "explain quote.show:open"
      Then the result includes "no test runs it"

  Rule: An edit calls for the tests of what it changed, before anything is built

    Scenario Outline: <what> calls for its own tests
      Given "<path>" has "<old>" replaced by "<new>" in the copy
      When I run pubtest "tests"
      Then the result includes "<said>"
      And the result does not include "<not>"

      Examples:
        | what                | path                       | old          | new          | said                | not             |
        | A function          | crates/tariff/src/rates.rs | 9            | 8            | A loaf of bread     | A tool          |
        | A method of a trait | crates/tariff/src/rates.rs | % on         | % for        | The rate itself     | A loaf of bread |
        | A plain comment     | crates/tariff/src/rates.rs | // The lower | // A lower   | nothing changed     | run:            |
        | A block comment     | crates/tariff/src/rates.rs | with one inside | with two  | nothing changed     | run:            |
        | A test in a module  | crates/tariff/src/rates.rs | food_is_low  | food_is_9    | nothing changed     | run:            |
        | A test of a crate   | crates/tariff/tests/gross.rs | fn food    | fn bread     | nothing changed     | run:            |
        | A function none ran | crates/tariff/src/rates.rs | OPENING[0]   | OPENING[1]   | tariff.rates:forgotten | A tool       |

    Scenario Outline: <what> calls for the tests of every module above its own
      Given "crates/tariff/src/rates.rs" has "<old>" replaced by "<new>" in the copy
      When I run pubtest "tests"
      Then the result includes "<changed>"
      And the result includes "A tool (2)"
      And the result includes "The rate itself"

      Examples:
        | what                             | old              | new              | changed                  |
        | A doc comment, which clap prints | /// One rate.    | /// A rate.      | tariff.rates (its own    |
        | A type                           | pub percent: u32 | percent: u32     | tariff.rates (its own    |
        | A signature                      | fn lower() -> u32 | fn lower() -> u64 | tariff.rates (its own  |
        | A constant                       | = percent(24)    | = percent(25)    | tariff.rates (its own    |
        | A function a constant is made by | number\n         | number + 1\n     | tariff.rates:percent     |

    Scenario Outline: <path> calls for the whole suite
      Given "<path>" gains the line "# more" in the copy
      When I run pubtest "tests --args"
      Then the result is "."

      Examples:
        | path       |
        | Cargo.toml |
        | Cargo.lock |

    Scenario: A committed file the manifest says is made from the code does not
      Given "items.json" gains the line "{}" in the copy
      When I run pubtest "tests"
      Then the result includes "nothing changed"

  Rule: Without a traced run there is no answer

    Scenario Outline: <what> is refused
      Given <given>
      When I run pubtest "<command>"
      Then the result includes "<said>"
      And the result includes "exit 1"

      Examples:
        | what                       | given                          | command                    | said                                   |
        | A run that was not traced  | the copy is as it was linked   | links --data nowhere       | names no test: run the suite with      |
        | A build that is not there  | the copy is as it was linked   | links --programs nowhere   | say where the traced ones are          |
        | A build without coverage   | the copy's programs left no profile | links                 | built with -Cinstrument-coverage       |
        | A toolchain without LLVM's | the toolchain has no LLVM tools | links                     | rustup component add llvm-tools        |
        | No toolchain               | there is no Rust toolchain     | links                      | rustc is not there                     |
        | A profile that is broken   | the copy's profiles are broken | links                      | llvm-profdata failed                   |
