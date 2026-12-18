import copy
import itertools
import re
from collections.abc import Generator
from http.client import responses
from typing import (
    TYPE_CHECKING,
    Any,
    Optional,
    get_args,
)

from django.utils.termcolors import make_style
from pydantic import BaseModel
from pydantic.json_schema import JsonSchemaMode, JsonSchemaValue, models_json_schema

from ninja.constants import NOT_SET
from ninja.operation import Operation
from ninja.params.models import TModel, TModels
from ninja.schema import NinjaGenerateJsonSchema
from ninja.types import DictStrAny
from ninja.utils import normalize_path
from ninja.webhooks import Webhook, get_webhooks

if TYPE_CHECKING:
    from ninja import NinjaAPI  # pragma: no cover

REF_TEMPLATE: str = "#/components/schemas/{model}"

BODY_CONTENT_TYPES: dict[str, str] = {
    "body": "application/json",
    "form": "application/x-www-form-urlencoded",
    "file": "multipart/form-data",
}


def get_schema(api: "NinjaAPI", path_prefix: str = "") -> "OpenAPISchema":
    openapi = OpenAPISchema(api, path_prefix)
    return openapi


def document_schema_generator(models: set[type]) -> type[NinjaGenerateJsonSchema]:
    "A schema generator class that adds every model it generates to models"

    class DocumentGenerateJsonSchema(NinjaGenerateJsonSchema):
        def model_schema(self, schema: Any) -> JsonSchemaValue:
            models.add(schema["cls"])
            return super().model_schema(schema)

    return DocumentGenerateJsonSchema


bold_red_style = make_style(opts=("bold",), fg="red")


class OpenAPISchema(dict):
    def __init__(self, api: "NinjaAPI", path_prefix: str) -> None:
        self.api = api
        self.path_prefix = path_prefix
        self.schemas: DictStrAny = {}
        self.models: set[type] = set()  # the models met in this document
        self.schema_generator = document_schema_generator(self.models)
        self.securitySchemes: DictStrAny = {}
        self.all_operation_ids: set = set()
        extra_info = api.openapi_extra.get("info", {})
        super().__init__([
            ("openapi", "3.1.0"),
            (
                "info",
                {
                    "title": api.title,
                    "version": api.version,
                    "description": api.description,
                    **extra_info,
                },
            ),
            ("paths", self.get_paths()),
            ("components", self.get_components()),
            ("servers", api.servers),
        ])
        webhooks = self.get_webhooks()
        if webhooks:
            self["webhooks"] = {**api.openapi_extra.get("webhooks", {}), **webhooks}
        for k, v in api.openapi_extra.items():
            if k not in self:
                self[k] = v
        self.rename_schemas_per_document()

    def rename_schemas_per_document(self) -> None:
        """
        create_schema() (and so ModelSchema) gives a schema a counter suffix
        when an earlier schema has its name, even one used only in another
        NinjaAPI (#1668). Here a schema loses that suffix when every earlier
        schema of its name is used only by other NinjaAPI instances, and no
        schema of this document has the name without it. With one NinjaAPI
        nothing changes.
        """
        from ninja.main import NinjaAPI
        from ninja.orm.factory import factory

        apis = [ref() for ref in list(NinjaAPI._instances.values())]  # a snapshot
        others = [api for api in apis if api is not None and api is not self.api]
        foreign = api_models(others) - api_models([self.api]) - self.models
        model_names = [m.__name__ for m in self.models]
        renames = {
            model.__name__: name
            for model, name in factory.get_names_without(foreign).items()
            # the model is here under a name of its own, the new name is free
            if model in self.models
            and model_names.count(model.__name__) == 1
            and model.__name__ in self.schemas
            and name not in self.schemas
        }
        if not renames:
            return
        refs = {
            REF_TEMPLATE.format(model=k): REF_TEMPLATE.format(model=v)
            for k, v in renames.items()
        }
        for key in list(self):
            self[key] = replace_refs(self[key], refs)
        self.schemas = {
            renames.get(k, k): v for k, v in self["components"]["schemas"].items()
        }
        self["components"]["schemas"] = self.schemas
        for old, new in renames.items():
            if self.schemas[new].get("title") == old:  # not a title of its own
                self.schemas[new]["title"] = new

    def get_paths(self) -> DictStrAny:
        result: DictStrAny = {}
        # Use bound routers to ensure operations have correct auth/throttle/tags
        for bound_router in self.api._get_bound_routers():
            for path, path_view in bound_router.path_operations.items():
                full_path = "/".join([i for i in (bound_router.prefix, path) if i])
                full_path = "/" + self.path_prefix + full_path
                full_path = normalize_path(full_path)
                full_path = re.sub(
                    r"{[^}:]+:", "{", full_path
                )  # remove path converters
                path_methods = self.methods(path_view.operations)
                if path_methods:
                    try:
                        result[full_path].update(path_methods)
                    except KeyError:
                        result[full_path] = path_methods

        return result

    def get_webhooks(self) -> DictStrAny:
        result: DictStrAny = {}
        for webhook in get_webhooks(self.api):
            if webhook.include_in_schema:
                result.setdefault(webhook.name, {})[webhook.method] = (
                    self.webhook_details(webhook)
                )
        return result

    def webhook_details(self, webhook: Webhook) -> DictStrAny:
        result: DictStrAny = {"summary": webhook.summary}

        if webhook.operation_id:
            result["operationId"] = webhook.operation_id

        if webhook.description:
            result["description"] = webhook.description

        if webhook.tags:
            result["tags"] = webhook.tags

        if webhook.deprecated:
            result["deprecated"] = webhook.deprecated

        payload_schema = self._create_ref_schema(webhook.schema, mode="serialization")
        result["requestBody"] = {
            "content": {self.api.renderer.media_type: {"schema": payload_schema}},
            "required": True,
        }
        result["responses"] = {200: {"description": responses[200]}}

        if webhook.openapi_extra:
            self.deep_dict_update(result, webhook.openapi_extra)

        return result

    def _create_ref_schema(
        self, model: type[BaseModel], mode: JsonSchemaMode = "validation"
    ) -> DictStrAny:
        "Adds model to components/schemas and returns a $ref to it"
        refs, top_level = models_json_schema(
            [(model, mode)],
            ref_template=REF_TEMPLATE,
            schema_generator=self.schema_generator,
        )
        self.add_schema_definitions(top_level.get("$defs", {}))
        return refs[(model, mode)]

    def methods(self, operations: list) -> DictStrAny:
        result = {}
        for op in operations:
            if op.include_in_schema:
                operation_details = self.operation_details(op)
                for method in op.methods:
                    result[method.lower()] = operation_details
        return result

    def deep_dict_update(
        self, main_dict: dict[Any, Any], update_dict: dict[Any, Any]
    ) -> None:
        for key in update_dict:
            if (
                key in main_dict
                and isinstance(main_dict[key], dict)
                and isinstance(update_dict[key], dict)
            ):
                self.deep_dict_update(
                    main_dict[key], update_dict[key]
                )  # pragma: no cover
            elif (
                key in main_dict
                and isinstance(main_dict[key], list)
                and isinstance(update_dict[key], list)
            ):
                main_dict[key].extend(update_dict[key])
            else:
                main_dict[key] = update_dict[key]

    def operation_details(self, operation: Operation) -> DictStrAny:
        op_id = operation.operation_id or self.api.get_openapi_operation_id(operation)
        if op_id in self.all_operation_ids:
            print(
                bold_red_style(
                    f'Warning: operation_id "{op_id}" is already used (Try giving a different name to: {operation.view_func.__module__}.{operation.view_func.__name__})'
                )
            )
        self.all_operation_ids.add(op_id)
        result = {
            "operationId": op_id,
            "summary": operation.summary,
            "parameters": self.operation_parameters(operation),
            "responses": self.responses(operation),
        }

        if operation.description:
            result["description"] = operation.description

        if operation.tags:
            result["tags"] = operation.tags

        if operation.deprecated:
            result["deprecated"] = operation.deprecated  # type: ignore

        body = self.request_body(operation)
        if body:
            result["requestBody"] = body

        security = self.operation_security(operation)
        if security:
            result["security"] = security

        if operation.openapi_extra:
            self.deep_dict_update(result, operation.openapi_extra)

        return result

    def operation_parameters(self, operation: Operation) -> list[DictStrAny]:
        result = []
        for model in operation.models:
            if model.__ninja_param_source__ not in BODY_CONTENT_TYPES:
                result.extend(self._extract_parameters(model))
        return result

    def _extract_parameters(self, model: TModel) -> list[DictStrAny]:
        result = []

        schema = model.model_json_schema(
            ref_template=REF_TEMPLATE,
            schema_generator=self.schema_generator,
        )

        required = set(schema.get("required", []))
        properties = schema["properties"]

        if "$defs" in schema:
            self.add_schema_definitions(copy.deepcopy(schema["$defs"]))

        for name, details in properties.items():
            is_required = name in required
            p_name: str
            p_schema: DictStrAny
            p_required: bool
            for p_name, p_schema, p_required in flatten_properties(
                name, details, is_required, schema.get("$defs", {})
            ):
                if not p_schema.get("include_in_schema", True):
                    continue

                param = {
                    "in": model.__ninja_param_source__,
                    "name": p_name,
                    "schema": p_schema,
                    "required": p_required,
                }

                # copy description from schema description to param description
                if "description" in p_schema:
                    param["description"] = p_schema["description"]
                # Parameter `examples` is a map of Example Objects,
                # while JSON Schema `examples` is a list of plain values
                examples = p_schema.get("examples")
                if isinstance(examples, list):  # Field(examples=["a", "b"])
                    param["examples"] = {
                        f"example{i}": {"value": v} for i, v in enumerate(examples)
                    }
                elif isinstance(examples, dict):  # Query(examples={"a": {...}})
                    param["examples"] = examples
                    param["schema"] = {
                        **p_schema,
                        "examples": [
                            e["value"]
                            for e in examples.values()
                            if isinstance(e, dict) and "value" in e
                        ],
                    }
                elif "example" in p_schema:
                    param["example"] = p_schema["example"]
                if "deprecated" in p_schema:
                    param["deprecated"] = p_schema["deprecated"]

                result.append(param)

        return result

    def _flatten_schema(self, model: TModel) -> DictStrAny:
        params = self._extract_parameters(model)
        flattened = {
            "title": model.__name__,  # type: ignore
            "type": "object",
            "properties": {p["name"]: p["schema"] for p in params},
        }
        required = [p["name"] for p in params if p["required"]]
        if required:
            flattened["required"] = required
        return flattened

    def _create_schema_from_model(
        self,
        model: TModel,
        by_alias: bool = True,
        remove_level: bool = True,
        mode: JsonSchemaMode = "validation",
    ) -> tuple[DictStrAny, bool]:
        if hasattr(model, "__ninja_flatten_map__"):
            schema = self._flatten_schema(model)
        else:
            schema = model.model_json_schema(
                ref_template=REF_TEMPLATE,
                by_alias=by_alias,
                schema_generator=self.schema_generator,
                mode=mode,
            ).copy()

        # move Schemas from definitions
        if schema.get("$defs"):
            self.add_schema_definitions(schema.pop("$defs"))

        if remove_level and len(schema["properties"]) == 1:
            name, details = list(schema["properties"].items())[0]

            # ref = details["$ref"]
            required = name in schema.get("required", {})
            return details, required
        else:
            return schema, True

    def _create_multipart_schema_from_models(
        self,
        models: TModels,
        mode: JsonSchemaMode = "validation",
    ) -> tuple[DictStrAny, str]:
        # We have File and Form or Body, so we need to use multipart (File)
        content_type = BODY_CONTENT_TYPES["file"]

        # get the various schemas
        result = merge_schemas([
            self._create_schema_from_model(model, remove_level=False)[0]
            for model in models
        ])
        result["title"] = "MultiPartBodyParams"

        return result, content_type

    def request_body(self, operation: Operation) -> DictStrAny:
        models = [
            m
            for m in operation.models
            if m.__ninja_param_source__ in BODY_CONTENT_TYPES
        ]
        if not models:
            return {}

        if len(models) == 1:
            model = models[0]
            content_type = BODY_CONTENT_TYPES[model.__ninja_param_source__]
            schema, required = self._create_schema_from_model(
                model,
                remove_level=model.__ninja_param_source__ == "body",
                mode="validation",
            )
        else:
            schema, content_type = self._create_multipart_schema_from_models(
                models, mode="validation"
            )
            required = True

        media_type: DictStrAny = {"schema": schema}
        form_arrays = {}
        for model in models:
            if model.__ninja_param_source__ != "form":
                continue
            for field in getattr(model, "__ninja_collection_fields__", ()):
                prop = schema["properties"].get(field, {})
                if prop.get("type") == "array" or any(
                    branch.get("type") == "array" for branch in prop.get("anyOf", ())
                ):
                    # Some clients default to sending comma-separated form
                    # arrays unless the repeated-field encoding is explicit.
                    form_arrays[field] = {"style": "form", "explode": True}
        if form_arrays:
            media_type["encoding"] = form_arrays

        return {
            "content": {content_type: media_type},
            "required": required,
        }

    def responses(self, operation: Operation) -> dict[int, DictStrAny]:
        assert bool(operation.response_models), f"{operation.response_models} empty"

        result = {}
        for status, model in operation.response_models.items():
            if status == Ellipsis:
                continue  # it's not yet clear what it means if user wants to output any other code

            description = responses.get(status, "Unknown Status Code")
            details: dict[int, Any] = {status: {"description": description}}
            if model not in [None, NOT_SET]:
                # ::TODO:: test this: by_alias == True
                schema = self._create_schema_from_model(
                    model, by_alias=operation.by_alias, mode="serialization"
                )[0]
                if operation.stream_format is not None:
                    details[status]["content"] = (
                        operation.stream_format.openapi_content_schema(schema)
                    )
                else:
                    details[status]["content"] = {
                        self.api.renderer.media_type: {"schema": schema}
                    }
            result.update(details)

        return result

    def operation_security(self, operation: Operation) -> Optional[list[DictStrAny]]:
        if not operation.auth_callbacks:
            return None
        result = []
        for auth in operation.auth_callbacks:
            if hasattr(auth, "openapi_security_schema"):
                scopes: list[DictStrAny] = []  # TODO: scopes
                name = auth.__class__.__name__
                result.append({name: scopes})  # TODO: check if unique
                self.securitySchemes[name] = auth.openapi_security_schema
        return result

    def get_components(self) -> DictStrAny:
        result = {"schemas": self.schemas}
        if self.securitySchemes:
            result["securitySchemes"] = self.securitySchemes
        return result

    def add_schema_definitions(self, definitions: dict) -> None:
        # TODO: check if schema["definitions"] are unique
        # if not - workaround (maybe use pydantic.schema.schema(models)) to process list of models
        # assert set(definitions.keys()) - set(self.schemas.keys()) == set()
        # ::TODO:: this is broken in interesting ways for by_alias,
        #     because same schema (name) can have different values
        self.schemas.update(definitions)


def flatten_properties(
    prop_name: str,
    prop_details: DictStrAny,
    prop_required: bool,
    definitions: DictStrAny,
) -> Generator[tuple[str, DictStrAny, bool], None, None]:
    """
    extracts all nested model's properties into flat properties
    (used f.e. in GET params with multiple arguments and models)
    """
    optional_model = _optional_model_definition(prop_details, definitions)
    if "allOf" in prop_details:
        resolve_allOf(prop_details, definitions)
        if len(prop_details["allOf"]) == 1 and "enum" in prop_details["allOf"][0]:
            # is_required = "default" not in prop_details
            yield prop_name, prop_details, prop_required
        else:  # pragma: no cover
            # TODO: this code was for pydanitc 1.7+ ... <2.9 - check if this is still needed
            for item in prop_details["allOf"]:
                yield from flatten_properties("", item, True, definitions)

    elif "items" in prop_details and "$ref" in prop_details["items"]:
        def_name = prop_details["items"]["$ref"].rsplit("/", 1)[-1]
        prop_details["items"].update(definitions[def_name])
        del prop_details["items"]["$ref"]  # seems num data is there so ref not needed
        yield prop_name, prop_details, prop_required

    elif optional_model is not None:
        # Optional[Model]: its fields are flattened, and none is required
        for p_name, p_details, _ in flatten_properties(
            prop_name, optional_model, False, definitions
        ):
            yield p_name, p_details, False

    elif "$ref" in prop_details:
        def_name = prop_details["$ref"].split("/")[-1]
        definition = definitions[def_name]
        yield from flatten_properties(prop_name, definition, prop_required, definitions)

    elif "properties" in prop_details:
        required = set(prop_details.get("required", []))
        for k, v in prop_details["properties"].items():
            is_required = k in required
            yield from flatten_properties(k, v, is_required, definitions)
    else:
        yield prop_name, prop_details, prop_required


def _optional_model_definition(
    prop_details: DictStrAny, definitions: DictStrAny
) -> Optional[DictStrAny]:
    "Returns the model definition for an `anyOf: [$ref, null]` property"
    choices = prop_details.get("anyOf", [])
    if len(choices) != 2 or {"type": "null"} not in choices:
        return None
    ref = next(c for c in choices if c != {"type": "null"}).get("$ref")
    definition = definitions.get(ref.split("/")[-1]) if ref else None
    return definition if definition and "properties" in definition else None


def resolve_allOf(details: DictStrAny, definitions: DictStrAny) -> None:
    """
    resolves all $ref's in 'allOf' section
    """
    for item in details["allOf"]:
        if "$ref" in item:
            def_name = item["$ref"].rsplit("/", 1)[-1]
            item.update(definitions[def_name])
            del item["$ref"]


def merge_schemas(schemas: list[DictStrAny]) -> DictStrAny:
    result = schemas[0]
    for scm in schemas[1:]:
        result["properties"].update(scm["properties"])

    required_list = result.get("required", [])
    required_list.extend(
        itertools.chain.from_iterable(
            schema.get("required", ()) for schema in schemas[1:]
        )
    )
    if required_list:
        result["required"] = required_list
    return result


def api_models(apis: list["NinjaAPI"]) -> set[type]:
    "Every model the routes and webhooks of apis use, include_in_schema=False too"
    routers = [reg[1] for api in apis for reg in api._router_registrations]
    seen: set[Any] = set()
    todo: list[Any] = []
    while routers:
        router = routers.pop()
        if router in seen:
            continue
        seen.add(router)
        routers.extend(r for _, r, _ in router._routers)  # nested routers
        todo.extend(webhook.schema for webhook in router.webhooks.values())
        for path_view in router.path_operations.values():
            for operation in path_view.operations:
                todo.extend(operation.models)
                todo.extend(operation.response_models.values())
    models: set[type] = set()
    while todo:
        annotation = todo.pop()
        if get_args(annotation):  # list[X], Optional[X], ...
            todo.extend(get_args(annotation))
        elif (
            isinstance(annotation, type)
            and issubclass(annotation, BaseModel)
            and annotation not in models
        ):
            models.add(annotation)
            todo.extend(f.annotation for f in annotation.model_fields.values())
    return models


def replace_refs(value: Any, refs: dict[str, str]) -> Any:
    "Returns a copy of value with every string found in refs replaced"
    if isinstance(value, dict):
        return {k: replace_refs(v, refs) for k, v in value.items()}
    if isinstance(value, list):
        return [replace_refs(v, refs) for v in value]
    if isinstance(value, str):
        return refs.get(value, value)
    return value
