Release type: minor

Allow mapping custom GraphQL scalars to Python type annotations via `PythonPlugin(..., scalar_map=...)` and `--config` / `--scalar` in `strawberry codegen`, and fall back to `Any` with a warning instead of raising `AssertionError` for unmapped scalars without a `python_type`.
