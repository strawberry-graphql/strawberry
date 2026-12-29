from libcst.codemod import CodemodTest

from strawberry.codemods.schema_config import ConvertSchemaConfigToOptions


class TestConvertSchemaConfigToOptions(CodemodTest):
    TRANSFORM = ConvertSchemaConfigToOptions

    def test_single_option(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(query=Query, config=StrawberryConfig(auto_camel_case=False))
        """

        after = """
            import strawberry

            schema = strawberry.Schema(query=Query, auto_camel_case=False)
        """

        self.assertCodemod(before, after)

    def test_several_options(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(query=Query, config=StrawberryConfig(auto_camel_case=False, relay_max_results=10))
        """

        after = """
            import strawberry

            schema = strawberry.Schema(query=Query, auto_camel_case=False, relay_max_results=10)
        """

        self.assertCodemod(before, after)

    def test_empty_config_is_dropped(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(query=Query, config=StrawberryConfig())
        """

        after = """
            import strawberry

            schema = strawberry.Schema(query=Query)
        """

        self.assertCodemod(before, after)

    def test_multiline_call_stays_multiline(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(
                query=Query,
                config=StrawberryConfig(auto_camel_case=False, sort_schema=True),
            )
        """

        after = """
            import strawberry

            schema = strawberry.Schema(
                query=Query,
                auto_camel_case=False,
                sort_schema=True,
            )
        """

        self.assertCodemod(before, after)

    def test_keeps_the_closing_parenthesis_on_its_own_line(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(
                query=Query, config=StrawberryConfig(name_converter=converter)
            )
        """

        after = """
            import strawberry

            schema = strawberry.Schema(
                query=Query, name_converter=converter
            )
        """

        self.assertCodemod(before, after)

    def test_federation_schema(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.federation.Schema(query=Query, config=StrawberryConfig(auto_camel_case=False))
        """

        after = """
            import strawberry

            schema = strawberry.federation.Schema(query=Query, auto_camel_case=False)
        """

        self.assertCodemod(before, after)

    def test_imported_schema_name(self) -> None:
        before = """
            from strawberry import Schema
            from strawberry.schema.config import StrawberryConfig

            schema = Schema(query=Query, config=StrawberryConfig(auto_camel_case=False))
        """

        after = """
            from strawberry import Schema

            schema = Schema(query=Query, auto_camel_case=False)
        """

        self.assertCodemod(before, after)

    def test_batching_config_as_dict(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(query=Query, config=StrawberryConfig(batching_config={"max_operations": 5}))
        """

        after = """
            import strawberry

            schema = strawberry.Schema(query=Query, max_batch_operations=5)
        """

        self.assertCodemod(before, after)

    def test_batching_config_as_call(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import BatchingConfig, StrawberryConfig

            schema = strawberry.Schema(query=Query, config=StrawberryConfig(batching_config=BatchingConfig(max_operations=5)))
        """

        after = """
            import strawberry

            schema = strawberry.Schema(query=Query, max_batch_operations=5)
        """

        self.assertCodemod(before, after)

    def test_keeps_import_when_still_used(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            other = StrawberryConfig(auto_camel_case=False)
            schema = strawberry.Schema(query=Query, config=StrawberryConfig(auto_camel_case=False))
        """

        after = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            other = StrawberryConfig(auto_camel_case=False)
            schema = strawberry.Schema(query=Query, auto_camel_case=False)
        """

        self.assertCodemod(before, after)

    def test_keeps_batching_config_import_when_still_used(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import BatchingConfig, StrawberryConfig

            batching: BatchingConfig = {"max_operations": 5}
            schema = strawberry.Schema(query=Query, config=StrawberryConfig(batching_config=BatchingConfig(max_operations=5)))
        """

        after = """
            import strawberry
            from strawberry.schema.config import BatchingConfig

            batching: BatchingConfig = {"max_operations": 5}
            schema = strawberry.Schema(query=Query, max_batch_operations=5)
        """

        self.assertCodemod(before, after)

    def test_leaves_config_variable_alone(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            config = StrawberryConfig(auto_camel_case=False)
            schema = strawberry.Schema(query=Query, config=config)
        """

        self.assertCodemod(before, before)

    def test_leaves_unsupported_option_alone(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(
                query=Query,
                config=StrawberryConfig(_unsafe_disable_same_type_validation=True),
            )
        """

        self.assertCodemod(before, before)

    def test_leaves_unpacked_options_alone(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(query=Query, config=StrawberryConfig(**options))
        """

        self.assertCodemod(before, before)

    def test_leaves_unknown_batching_config_alone(self) -> None:
        before = """
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            schema = strawberry.Schema(query=Query, config=StrawberryConfig(batching_config=batching))
        """

        self.assertCodemod(before, before)

    def test_leaves_non_schema_calls_alone(self) -> None:
        before = """
            from strawberry.schema.config import StrawberryConfig

            convert_arguments(
                args,
                arguments,
                scalar_registry=DEFAULT_SCALAR_REGISTRY,
                config=StrawberryConfig(),
            )
        """

        self.assertCodemod(before, before)

    def test_leaves_other_config_arguments_alone(self) -> None:
        before = """
            schema = SomethingElse(query=Query, config=SomeOtherConfig(auto_camel_case=False))
        """

        self.assertCodemod(before, before)
