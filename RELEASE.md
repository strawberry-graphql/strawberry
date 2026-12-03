---
release type: minor
---

This release fixes `strawberry dev` listening on every network interface by
default: it now listens on `127.0.0.1`. It also pins the Apollo Sandbox and
Pathfinder IDE pages to known versions and adds a production checklist to the
deployment docs.

- `strawberry dev` now binds to the loopback interface instead of `0.0.0.0`. The
  development server runs with debugging enabled and accepts requests from any
  origin, so it is no longer reachable from other machines unless you ask for
  it. If you reach it from a Docker container with a published port, a dev
  container or another device on your network, pass `--host 0.0.0.0`.
- The Apollo Sandbox page loads Apollo's script from the `v2` path of Apollo's
  CDN instead of `_latest`, and the Pathfinder page pins the versions of React,
  React DOM and scheduler that esm.sh resolves for Pathfinder. Neither page can
  use subresource integrity hashes; use GraphiQL, which does, if you need them.
- The [deployment guide](https://strawberry.rocks/docs/operations/deployment)
  now walks through the settings to review before going to production.

See the
[0.345.0 breaking changes](https://strawberry.rocks/docs/breaking-changes/0.345.0)
for what to check when upgrading.
