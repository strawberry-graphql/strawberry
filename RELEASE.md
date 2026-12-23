Release type: minor

This release adds `--shared-fragments` to `strawberry codegen` (and `shared_fragments=True` to `PythonPlugin`) to emit fragment-derived classes once in a shared `fragments.py` module and import them from operation modules.
