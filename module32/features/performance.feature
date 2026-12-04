Feature: Factory production performance gate
  Scenario: Peak OEE calculation workload
    Given the factory API is healthy
    When the peak performance workload runs
    Then the performance gate must pass
