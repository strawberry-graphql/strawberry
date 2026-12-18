from unittest.mock import Mock

import pytest
from opentelemetry.trace import Span, TracerProvider

from strawberry.exceptions import StrawberryGraphQLError
from strawberry.extensions import LifecycleStep
from strawberry.extensions.tracing.opentelemetry import (
    OpenTelemetryExtension,
    OpenTelemetryExtensionSync,
)


def test_span_holder_initialization():
    extension = OpenTelemetryExtension()
    assert extension._span_holder == {}
    extension._span_holder[LifecycleStep.OPERATION] = Mock(spec=Span)
    extension = OpenTelemetryExtension()
    assert extension._span_holder == {}
    tracer_provider = Mock(spec=TracerProvider)
    extension = OpenTelemetryExtension(tracer_provider=tracer_provider)
    assert tracer_provider.get_tracer.called


def test_span_holder_initialization_sync():
    extension = OpenTelemetryExtensionSync()
    assert extension._span_holder == {}
    extension._span_holder[LifecycleStep.OPERATION] = Mock(spec=Span)
    extension = OpenTelemetryExtensionSync()
    assert extension._span_holder == {}
    tracer_provider = Mock(spec=TracerProvider)
    extension = OpenTelemetryExtension(tracer_provider=tracer_provider)
    assert tracer_provider.get_tracer.called


def test_ignore_exceptions_normalization_and_validation():
    ext_class = OpenTelemetryExtension(ignore_exceptions=StrawberryGraphQLError)
    assert ext_class._should_ignore_exception(StrawberryGraphQLError("denied"))
    assert not ext_class._should_ignore_exception(RuntimeError("boom"))

    ext_iter = OpenTelemetryExtension(ignore_exceptions=[ValueError, KeyError])
    assert ext_iter._should_ignore_exception(ValueError("bad"))
    assert ext_iter._should_ignore_exception(KeyError("missing"))
    assert not ext_iter._should_ignore_exception(RuntimeError("boom"))

    ext_pred = OpenTelemetryExtension(
        ignore_exceptions=lambda exc: (
            isinstance(exc, RuntimeError) and "known denial" in str(exc)
        )
    )
    assert ext_pred._should_ignore_exception(RuntimeError("known denial"))
    assert not ext_pred._should_ignore_exception(RuntimeError("unexpected crash"))

    class CallableIterableFilter:
        def __call__(self, exc: BaseException) -> bool:
            return isinstance(exc, RuntimeError)

        def __iter__(self):
            return iter(())

    ext_callable_iter = OpenTelemetryExtension(
        ignore_exceptions=CallableIterableFilter()
    )
    assert ext_callable_iter._should_ignore_exception(RuntimeError("denied"))
    assert not ext_callable_iter._should_ignore_exception(ValueError("other"))

    with pytest.raises(TypeError):
        OpenTelemetryExtension(ignore_exceptions=int)  # type: ignore[arg-type]

    with pytest.raises(TypeError):
        OpenTelemetryExtension(ignore_exceptions=[ValueError, int])

    with pytest.raises(TypeError):
        OpenTelemetryExtension(ignore_exceptions=123)  # type: ignore[arg-type]
