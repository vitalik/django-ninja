import inspect
import typing
from typing import Annotated, Any, Callable, Optional, get_args, get_origin

from django.http import HttpRequest, HttpResponseForbidden
from django.middleware.csrf import CsrfViewMiddleware
from typing_extensions import TypeAliasType

__all__ = [
    "check_csrf",
    "normalize_path",
    "contribute_operation_callback",
]


def replace_path_param_notation(path: str) -> str:
    return path.replace("{", "<").replace("}", ">")


def normalize_path(path: str) -> str:
    while "//" in path:
        path = path.replace("//", "/")
    return path


def _no_view() -> None:
    pass  # pragma: no cover


def check_csrf(
    request: HttpRequest, callback: Callable = _no_view
) -> Optional[HttpResponseForbidden]:
    mware = CsrfViewMiddleware(lambda x: HttpResponseForbidden())  # pragma: no cover
    request.csrf_processing_done = False  # type: ignore
    mware.process_request(request)
    return mware.process_view(request, callback, (), {})


def is_async_callable(f: Callable[..., Any]) -> bool:
    return inspect.iscoroutinefunction(f) or inspect.iscoroutinefunction(
        getattr(f, "__call__", None)
    )


def is_optional_type(t: type[Any]) -> bool:
    try:
        return type(None) in t.__args__
    except AttributeError:
        return False


_TYPE_ALIAS_TYPES = (TypeAliasType, getattr(typing, "TypeAliasType", TypeAliasType))


def inspect_field_annotation(annotation: Any) -> tuple[Any, list[Any]]:
    """Inspect named aliases without changing the annotation used for validation."""
    metadata: list[Any] = []
    seen_aliases: set[int] = set()
    while True:
        if get_origin(annotation) is Annotated:
            annotation, *extras = get_args(annotation)
            metadata.extend(extras)
        elif isinstance(annotation, _TYPE_ALIAS_TYPES):
            if id(annotation) in seen_aliases:
                break
            seen_aliases.add(id(annotation))
            try:
                annotation = annotation.__value__
            except NameError:
                # Let Pydantic handle unresolved forward references.
                break
        else:
            break
    return annotation, metadata


def contribute_operation_callback(
    func: Callable[..., Any], callback: Callable[..., Any]
) -> None:
    if not hasattr(func, "_ninja_contribute_to_operation"):
        func._ninja_contribute_to_operation = []  # type: ignore
    func._ninja_contribute_to_operation.append(callback)  # type: ignore


def contribute_operation_args(
    func: Callable[..., Any], arg_name: str, arg_type: type, arg_source: Any
) -> None:
    if not hasattr(func, "_ninja_contribute_args"):
        func._ninja_contribute_args = []  # type: ignore
    func._ninja_contribute_args.append((arg_name, arg_type, arg_source))  # type: ignore
