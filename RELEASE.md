---
release type: patch
---

This release fixes the `Base64` scalar silently dropping characters that are not
part of the standard alphabet, which returned corrupted bytes.

For example, URL-safe input such as `-__-AQID` used to decode to the wrong value
without an error. It now fails with a validation error, like `Base16` and
`Base32` already do. Line breaks and other whitespace are still accepted.
