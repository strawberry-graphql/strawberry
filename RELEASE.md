---
release type: patch
---

This release fixes error masking and error reporting for documents that fail to parse when `ParserCache` is enabled.

`ParserCache` parses the document in its `on_parse` hook, so a syntax error was raised by the hook itself rather than by the schema's own parse call. That error skipped the schema's error handling: `MaskErrors` could not mask it, and `subscribe` raised `GraphQLSyntaxError` to the caller instead of returning a result with errors. Both now behave the same way with and without `ParserCache`.

A parsing extension whose hook fails for any other reason is answered as a pre-execution result too, so the error processors and `MaskErrors` see it there as well, and an extension reading `pre_execution_errors` while its results are collected sees the parse error on both the sync and the async path.
