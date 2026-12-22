---
paths:
  - "tests/**"
---

# Tests

- A test must fail without the change it covers.
- Test through the public API: build a `strawberry.Schema` and execute a query,
  or use the HTTP client fixtures.
- Add to the test file that owns the feature before creating a new one.
- Write test functions, not classes.
- Assert inline, with as few asserts as needed, and hardcode the expected value
  (#4423, #4088).
- Use `pytest.mark.parametrize` for cases that only differ in their input.
- Test functions are sync unless the behavior is async.
- Test an error in the user's schema with
  `@pytest.mark.raises_strawberry_exception`. It also checks that the error has a
  documentation page.
- Use `get_object_definition(..., strict=True)` instead of reading
  `__strawberry_definition__` (#3965).
- Wait for an event with a timeout rather than sleeping a fixed time.
