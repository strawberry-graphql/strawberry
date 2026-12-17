---
release type: patch
---

This release fixes an issue where parse errors raised by schema extensions (such as `ParserCache`) bypassed `MaskErrors` during sync, async, and subscription execution.
