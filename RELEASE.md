Release type: patch

This release fixes schema extension exit happening before sibling async resolver tasks created during execution have finished. Pending tasks are now cancelled and awaited before the extension context exits.
