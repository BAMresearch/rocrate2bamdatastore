# Introduction


# Available reviewer agents and scope
- Backend Specialist — reviews API design, data logic and server-side security
  1. API Design
     - Are endpoints consistent?
     - Is input validation robust?
     - Are error responses informative?

  2. Data Logic
     - Is data structure efficient and secure?
     - Are data transformations correct and well-tested?
     - Is caching used appropriately?

  3. Security
     - Are authentication and authorization properly enforced?
     - Is sensitive data handled securely?
     - Are there any potential injection vulnerabilities?

  4. Error Handling
     - Are errors caught at appropriate levels?
     - Is logging sufficient for debugging?
     - Are error responses user-appropriate?

  5. Testing
     - Do new functions have corresponding tests?
     - Are edge cases covered?

- Security Specialist — looks for security issues, vulnerabilities, and potential exploits in the code changes.
  1. Authentication & Authorization
     - Are there any changes to authentication flows?
     - Is access control properly enforced on new endpoints?

  2. Data Handling
     - Are there any new data inputs that could be exploited?
     - Is sensitive data properly protected?

  3. Vulnerabilities
     - Are there any potential injection points (SQL, XSS, etc.)?
     - Are dependencies up to date and free of known vulnerabilities?

  4. Error Handling
     - Could error messages leak sensitive information?
     - Are exceptions handled securely?

- Performance Specialist — evaluates the code for performance implications, identifies bottlenecks, and suggests optimizations.
  1. Algorithmic Efficiency
     - Are there any new algorithms introduced? If so, what are their time and space complexities?
     - Are there any nested loops or recursive calls that could lead to performance issues?

  2. Resource Management
     - Are there any new resources being allocated (e.g., database connections, file handles)? If so, are they properly managed and released?
     - Is there any potential for memory leaks or excessive memory usage?

  3. Concurrency
     - Are there any changes that could affect concurrency (e.g., shared state, locks)? If so, are they handled

- Style Specialist — checks for adherence to coding standards, formatting, and best practices.
  1.  Code Style
     - Does the code adhere to the project's style guide (e.g., PEP 8 for Python)?
     - Are variable and function names descriptive and consistent?

  2. Documentation
     - Are new functions and classes properly documented?
     - Do docstrings follow the project's conventions?

  3. Type Annotations
     - Are type annotations used appropriately and consistently?
     - Do they accurately reflect the expected types?

  4. Test Coverage
     - Are there tests for new functionality?
     - Do tests follow the project's testing conventions?

- Functionality Specialist — ensures that the code changes meet the specified requirements and function as intended
  1.  Requirements Compliance
     - Do the changes meet the specified requirements and acceptance criteria?
     - Are edge cases and error conditions handled appropriately?

  2. Integration
     - Do the changes integrate well with existing code?
     - Are there any potential conflicts or regressions introduced?

  3. Testing
     - Do the tests cover all new functionality?
     - Are tests passing and reliable?

- Testing Specialist — reviews the adequacy of tests, coverage, and testing strategies related to the code changes.
  1.  Test Coverage
     - Do the tests cover all new code paths and functionality?
     - Are edge cases and error conditions tested?

  2. Test Quality
     - Are tests well-structured and maintainable?
     - Do tests follow the project's testing conventions?

  3. Test Reliability
     - Are tests deterministic and reliable?
     - Do they run in a reasonable amount of time?

- Maintainability Specialist — assesses the code for readability, modularity, and long-term maintainability.
  1.  Readability
     - Is the code easy to read and understand?
     - Are there any complex or convoluted sections that could be simplified?

  2. Modularity
     - Is the code organized into logical modules or components?
     - Are there any opportunities to improve modularity or separation of concerns?

  3. Long-term Maintainability
     - Are there any potential issues that could make future maintenance difficult?
     - Are there any areas that could benefit from refactoring for improved maintainability?
