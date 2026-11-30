Feature: The network a recording goes through, in Node
  Recording through the global fetch that is there at each call would record
  through a step's own one, which calls the recording again, without end.

  Scenario: A step's own global fetch is not the network
    Given the network a session that starts now records through
    And a step's own global fetch, which calls that network
    When I send a request with the global fetch
    Then the result is "the global fetch at the start, called 1 time by 1 call"

  Scenario: The network stays the same once the step's fetch is gone
    Given the network a session that starts now records through
    And a step's own global fetch, which calls that network
    And the step's own global fetch is taken away again
    When I send a request through the network
    Then the result is "the global fetch at the start, called 1 time by 0 calls"
