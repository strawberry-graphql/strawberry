Release type: minor

Add an optional `record_exception_filter` predicate to `OpenTelemetryExtension` (and `OpenTelemetryExtensionSync`) so callers can exclude expected exceptions such as permission denials from being recorded on resolver spans or setting span status to `ERROR`.
