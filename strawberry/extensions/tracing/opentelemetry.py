from __future__ import annotations

from collections.abc import Callable, Iterable
from copy import deepcopy
from inspect import isawaitable
from typing import (
    TYPE_CHECKING,
    Any,
)

from opentelemetry import trace
from opentelemetry.trace import SpanKind

from strawberry.extensions import LifecycleStep, SchemaExtension
from strawberry.extensions.utils import get_path_from_info

from .utils import should_skip_tracing

if TYPE_CHECKING:
    from collections.abc import Generator

    from graphql import GraphQLResolveInfo
    from opentelemetry.trace import Span, Tracer

    from strawberry.types.execution import ExecutionContext


DATETIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

ArgFilter = Callable[[dict[str, Any], "GraphQLResolveInfo"], dict[str, Any]]
ExceptionFilter = Callable[[BaseException], bool]
IgnoreExceptions = Iterable[type[BaseException]] | type[BaseException] | ExceptionFilter


class OpenTelemetryExtension(SchemaExtension):
    _arg_filter: ArgFilter | None
    _ignore_exception_types: tuple[type[BaseException], ...]
    _ignore_exception_predicate: ExceptionFilter | None
    _span_holder: dict[LifecycleStep, Span]
    _tracer: Tracer

    def __init__(
        self,
        *,
        execution_context: ExecutionContext | None = None,
        arg_filter: ArgFilter | None = None,
        tracer_provider: trace.TracerProvider | None = None,
        ignore_exceptions: IgnoreExceptions | None = None,
    ) -> None:
        self._arg_filter = arg_filter
        self._ignore_exception_types, self._ignore_exception_predicate = (
            self._normalize_ignore_exceptions(ignore_exceptions)
        )
        self._tracer = trace.get_tracer("strawberry", tracer_provider=tracer_provider)
        self._span_holder = {}
        if execution_context:
            self.execution_context = execution_context

    @staticmethod
    def _normalize_ignore_exceptions(
        ignore_exceptions: IgnoreExceptions | None,
    ) -> tuple[tuple[type[BaseException], ...], ExceptionFilter | None]:
        """Normalize an exception class, iterable of classes, or predicate."""
        if ignore_exceptions is None:
            return (), None
        if isinstance(ignore_exceptions, type):
            if not issubclass(ignore_exceptions, BaseException):
                raise TypeError(
                    "ignore_exceptions must contain BaseException subclasses or be a predicate"
                )
            return (ignore_exceptions,), None
        if callable(ignore_exceptions):
            return (), ignore_exceptions
        if isinstance(ignore_exceptions, Iterable):
            exception_types = tuple(ignore_exceptions)
            if not all(
                isinstance(exc_type, type) and issubclass(exc_type, BaseException)
                for exc_type in exception_types
            ):
                raise TypeError(
                    "ignore_exceptions must contain BaseException subclasses"
                )
            return exception_types, None
        raise TypeError(
            "ignore_exceptions must be an exception class, iterable of exception classes, or predicate"
        )

    def _should_ignore_exception(self, exc: BaseException) -> bool:
        """Return whether an exception should close the resolver span without recording an error."""
        if self._ignore_exception_types and isinstance(
            exc, self._ignore_exception_types
        ):
            return True
        if self._ignore_exception_predicate is not None:
            return bool(self._ignore_exception_predicate(exc))
        return False

    def on_operation(self) -> Generator[None, None, None]:
        self._operation_name = self.execution_context.operation_name
        span_name = (
            f"GraphQL Query: {self._operation_name}"
            if self._operation_name
            else "GraphQL Query"
        )

        self._span_holder[LifecycleStep.OPERATION] = self._tracer.start_span(
            span_name, kind=SpanKind.SERVER
        )
        self._span_holder[LifecycleStep.OPERATION].set_attribute("component", "graphql")

        if self.execution_context.query:
            self._span_holder[LifecycleStep.OPERATION].set_attribute(
                "query", self.execution_context.query
            )

        yield
        # If the client doesn't provide an operation name then GraphQL will
        # execute the first operation in the query string. This might be a named
        # operation but we don't know until the parsing stage has finished. If
        # that's the case we want to update the span name so that we have a more
        # useful name in our trace.
        if not self._operation_name and self.execution_context.operation_name:
            span_name = f"GraphQL Query: {self.execution_context.operation_name}"
            self._span_holder[LifecycleStep.OPERATION].update_name(span_name)
        self._span_holder[LifecycleStep.OPERATION].end()

    def on_validate(self) -> Generator[None, None, None]:
        ctx = trace.set_span_in_context(self._span_holder[LifecycleStep.OPERATION])
        self._span_holder[LifecycleStep.VALIDATION] = self._tracer.start_span(
            "GraphQL Validation",
            context=ctx,
        )
        yield
        self._span_holder[LifecycleStep.VALIDATION].end()

    def on_parse(self) -> Generator[None, None, None]:
        ctx = trace.set_span_in_context(self._span_holder[LifecycleStep.OPERATION])
        self._span_holder[LifecycleStep.PARSE] = self._tracer.start_span(
            "GraphQL Parsing", context=ctx
        )

        yield
        self._span_holder[LifecycleStep.PARSE].end()

    def filter_resolver_args(
        self, args: dict[str, Any], info: GraphQLResolveInfo
    ) -> dict[str, Any]:
        if not self._arg_filter:
            return args
        return self._arg_filter(deepcopy(args), info)

    def convert_dict_to_allowed_types(self, value: dict) -> str:
        return (
            "{"
            + ", ".join(
                f"{k}: {self.convert_to_allowed_types(v)}" for k, v in value.items()
            )
            + "}"
        )

    def convert_to_allowed_types(self, value: Any) -> Any:
        # Put these in decreasing order of use-cases to exit as soon as possible
        if isinstance(value, (bool, str, bytes, int, float)):
            return value
        if isinstance(value, (list, tuple, range)):
            return self.convert_list_or_tuple_to_allowed_types(value)
        if isinstance(value, dict):
            return self.convert_dict_to_allowed_types(value)
        if isinstance(value, (set, frozenset)):
            return self.convert_set_to_allowed_types(value)
        if isinstance(value, complex):
            return str(value)  # Convert complex numbers to strings
        if isinstance(value, (bytearray, memoryview)):
            return bytes(value)  # Convert bytearray and memoryview to bytes
        return str(value)

    def convert_set_to_allowed_types(self, value: set | frozenset) -> str:
        return (
            "{" + ", ".join(str(self.convert_to_allowed_types(x)) for x in value) + "}"
        )

    def convert_list_or_tuple_to_allowed_types(self, value: Iterable) -> str:
        return ", ".join(map(str, map(self.convert_to_allowed_types, value)))

    def add_tags(self, span: Span, info: GraphQLResolveInfo, kwargs: Any) -> None:
        graphql_path = ".".join(map(str, get_path_from_info(info)))

        span.set_attribute("component", "graphql")
        span.set_attribute("graphql.parentType", info.parent_type.name)
        span.set_attribute("graphql.path", graphql_path)

        if kwargs:
            filtered_kwargs = self.filter_resolver_args(kwargs, info)

            for kwarg, value in filtered_kwargs.items():
                converted_value = self.convert_to_allowed_types(value)
                span.set_attribute(f"graphql.param.{kwarg}", converted_value)

    async def resolve(
        self,
        _next: Callable,
        root: Any,
        info: GraphQLResolveInfo,
        *args: str,
        **kwargs: Any,
    ) -> Any:
        if should_skip_tracing(_next, info):
            result = _next(root, info, *args, **kwargs)

            if isawaitable(result):  # pragma: no cover
                result = await result

            return result

        ignored_error: BaseException | None = None
        with self._tracer.start_as_current_span(
            f"GraphQL Resolving: {info.field_name}",
            context=trace.set_span_in_context(
                self._span_holder[LifecycleStep.OPERATION]
            ),
        ) as span:
            self.add_tags(span, info, kwargs)
            try:
                result = _next(root, info, *args, **kwargs)

                if isawaitable(result):
                    result = await result
            except BaseException as exc:
                if not self._should_ignore_exception(exc):
                    raise
                ignored_error = exc
            else:
                return result

        raise ignored_error


class OpenTelemetryExtensionSync(OpenTelemetryExtension):
    def resolve(
        self,
        _next: Callable,
        root: Any,
        info: GraphQLResolveInfo,
        *args: str,
        **kwargs: Any,
    ) -> Any:
        if should_skip_tracing(_next, info):
            return _next(root, info, *args, **kwargs)

        ignored_error: BaseException | None = None
        with self._tracer.start_as_current_span(
            f"GraphQL Resolving: {info.field_name}",
            context=trace.set_span_in_context(
                self._span_holder[LifecycleStep.OPERATION]
            ),
        ) as span:
            self.add_tags(span, info, kwargs)
            try:
                result = _next(root, info, *args, **kwargs)
            except BaseException as exc:
                if not self._should_ignore_exception(exc):
                    raise
                ignored_error = exc
            else:
                return result

        raise ignored_error


__all__ = ["OpenTelemetryExtension", "OpenTelemetryExtensionSync"]
