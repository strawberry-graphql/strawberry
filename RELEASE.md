Release type: patch

This release fixes non-deterministic `QueryCodegen` type ordering across Python versions by replacing `cmp_to_key` partial-order sorting with an iterative topological sort.
