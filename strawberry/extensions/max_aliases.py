from collections.abc import Mapping
from functools import lru_cache

from graphql import (
    FieldNode,
    FragmentDefinitionNode,
    FragmentSpreadNode,
    GraphQLError,
    InlineFragmentNode,
    OperationDefinitionNode,
    ValidationContext,
    ValidationRule,
)

from strawberry.extensions.add_validation_rules import AddValidationRules


class MaxAliasesLimiter(AddValidationRules):
    """Add a validator to limit the number of aliases used.

    Example:

    ```python
    import strawberry
    from strawberry.extensions import MaxAliasesLimiter

    schema = strawberry.Schema(Query, extensions=[MaxAliasesLimiter(max_alias_count=15)])
    ```
    """

    def __init__(self, max_alias_count: int) -> None:
        """Initialize the MaxAliasesLimiter.

        Args:
            max_alias_count: The maximum number of aliases allowed in a GraphQL document.
        """
        validator = create_validator(max_alias_count)
        super().__init__([validator])


@lru_cache(maxsize=128)
def _create_validator_cached(max_alias_count: int) -> type[ValidationRule]:
    class MaxAliasesValidator(ValidationRule):
        def __init__(self, validation_context: ValidationContext) -> None:
            document = validation_context.document
            fragments = {
                definition.name.value: definition
                for definition in document.definitions
                if isinstance(definition, FragmentDefinitionNode)
            }
            def_that_can_contain_alias = (
                def_
                for def_ in document.definitions
                if isinstance(def_, OperationDefinitionNode)
            )
            # A fragment selects the same fields wherever it is spread, so its
            # alias count is computed once per document and reused by every
            # spread (and every operation) that references it
            fragment_counts: dict[str, int] = {}
            total_aliases = sum(
                count_fields_with_alias(
                    def_node, fragments, fragment_counts=fragment_counts
                )
                for def_node in def_that_can_contain_alias
            )
            if total_aliases > max_alias_count:
                msg = f"{total_aliases} aliases found. Allowed: {max_alias_count}"
                validation_context.report_error(GraphQLError(msg))

            super().__init__(validation_context)

    return MaxAliasesValidator


def create_validator(max_alias_count: int) -> type[ValidationRule]:
    """Create a validator that checks the number of aliases in a document.

    Args:
        max_alias_count: The maximum number of aliases allowed in a GraphQL document.
    """
    return _create_validator_cached(max_alias_count)


def count_fields_with_alias(
    selection_set_owner: (
        OperationDefinitionNode
        | FragmentDefinitionNode
        | FieldNode
        | InlineFragmentNode
    ),
    fragments: Mapping[str, FragmentDefinitionNode] | None = None,
    visited_fragments: frozenset[str] | None = None,
    fragment_counts: dict[str, int] | None = None,
) -> int:
    """Count the aliased fields selected by ``selection_set_owner``.

    Fragment spreads are expanded, so an alias inside a fragment is counted once
    per spread. ``visited_fragments`` holds the fragments on the current path and
    stops cyclic documents from recursing forever; ``fragment_counts`` memoises
    the count of every fragment walked so far, so a fragment that is spread many
    times (or by many operations) is walked once instead of once per spread.
    """
    if selection_set_owner.selection_set is None:
        return 0

    if visited_fragments is None:
        visited_fragments = frozenset()

    if fragment_counts is None:
        fragment_counts = {}

    result = 0

    for selection in selection_set_owner.selection_set.selections:
        if isinstance(selection, FieldNode) and selection.alias:
            result += 1
        if (
            isinstance(selection, (FieldNode, InlineFragmentNode))
            and selection.selection_set
        ):
            result += count_fields_with_alias(
                selection, fragments, visited_fragments, fragment_counts
            )
        if isinstance(selection, FragmentSpreadNode) and fragments:
            fragment_name = selection.name.value
            fragment = fragments.get(fragment_name)
            if fragment is None or fragment_name in visited_fragments:
                continue

            if fragment_name not in fragment_counts:
                fragment_counts[fragment_name] = count_fields_with_alias(
                    fragment,
                    fragments,
                    visited_fragments | {fragment_name},
                    fragment_counts,
                )

            result += fragment_counts[fragment_name]

    return result


__all__ = ["MaxAliasesLimiter"]
