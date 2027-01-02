---
release type: patch
---

This release fixes parse errors raised from an extension's `on_parse` hook bypassing `MaskErrors`.

When an extension parses the document itself (for example `ParserCache`), a syntax error is raised while the parsing context manager is entered, before the hook reaches its own `yield`. That error escaped the schema's parse-error handling, so `execute_sync` and `execute` returned the raw parser message instead of the masked one, and `subscribe` raised `GraphQLSyntaxError` instead of yielding an error result. Those errors are now treated like any other parse error.
