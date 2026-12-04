Release type: patch

Make `QueryCodegen` type ordering deterministic across Python versions by replacing `cmp_to_key` partial-order sorting with a post-order topological sort.
