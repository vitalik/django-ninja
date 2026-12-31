import asyncio
import inspect
import re
import typing
from sys import version_info
from typing import Any, Callable, ForwardRef

from django.urls import register_converter
from django.urls.converters import UUIDConverter

from ninja.types import DictStrAny

__all__ = [
    "get_typed_signature",
    "get_typed_annotation",
    "make_forwardref",
    "get_path_param_names",
    "is_async",
]

_FORWARDREF_KWARGS: dict[str, Any]
_STRING_KWARGS: dict[str, Any]

if version_info >= (3, 14):  # pragma: no cover
    import annotationlib

    _FORWARDREF_KWARGS = {
        "annotation_format": annotationlib.Format.FORWARDREF,
    }
    _STRING_KWARGS = {
        "annotation_format": annotationlib.Format.STRING,
    }
else:  # pragma: no cover
    _FORWARDREF_KWARGS = {}
    _STRING_KWARGS = {}


def get_typed_signature(call: Callable[..., Any]) -> inspect.Signature:
    "Finds call signature and resolves all forwardrefs"
    signature = inspect.signature(call, **_FORWARDREF_KWARGS)
    globalns = getattr(call, "__globals__", {})
    typed_params = [
        inspect.Parameter(
            name=param.name,
            kind=param.kind,
            default=param.default,
            annotation=get_typed_annotation(param, globalns),
        )
        for param in signature.parameters.values()
    ]
    typed_signature = inspect.Signature(typed_params)
    return typed_signature


def get_typed_annotation(param: inspect.Parameter, globalns: DictStrAny) -> Any:
    annotation = param.annotation
    if isinstance(annotation, str):
        annotation = make_forwardref(annotation, globalns)
    return annotation


# Private, but there is no public equivalent that evaluates a single annotation (https://github.com/python/cpython/issues/85668):
_typing_eval_type: Any = typing._eval_type  # type: ignore[attr-defined]


def _eval_type(value: Any, globalns: DictStrAny, localns: DictStrAny) -> Any:
    if version_info >= (3, 14):  # pragma: no cover
        # `prefer_fwd_module` makes `ForwardRef` instances that have a module set
        # use that module's namespace, as `typing.get_type_hints()` does.
        evaluated = _typing_eval_type(
            value, globalns, localns, type_params=None, prefer_fwd_module=True
        )
        # Starting in 3.14, `None` is no longer converted to `NoneType`:
        return type(None) if evaluated is None else evaluated
    elif version_info >= (3, 13):  # pragma: no cover
        return _typing_eval_type(value, globalns, localns, type_params=None)
    else:  # pragma: no cover
        return _typing_eval_type(value, globalns, localns)


# Vendored from Pydantic's `_typing_extra.try_eval_type()`:
def evaluate_forwardref(
    value: ForwardRef, globalns: DictStrAny, localns: DictStrAny
) -> Any:
    """Evaluate a forward reference, leaving it as is if a name can't be resolved."""
    try:
        try:
            return _eval_type(value, globalns, localns)
        except TypeError as e:  # pragma: no cover
            if not (
                version_info < (3, 10)
                and str(e).startswith("unsupported operand type(s) for |: ")
            ):
                raise
            # On Python 3.9, the `X | Y` syntax can only be evaluated
            # with the `eval_type_backport` package:
            try:
                from eval_type_backport import eval_type_backport
            except ImportError:
                raise TypeError(
                    f"Unable to evaluate type annotation {value.__forward_arg__!r}. If you are "
                    "making use of the new typing syntax (unions using `|` since Python 3.10), "
                    "you should either replace the use of new syntax with the existing "
                    "`typing` constructs or install the `eval_type_backport` package."
                ) from e
            return eval_type_backport(value, globalns, localns, try_default=False)
    except NameError:
        return value


def make_forwardref(annotation: str, globalns: DictStrAny) -> Any:
    forward_ref = ForwardRef(annotation)
    return evaluate_forwardref(forward_ref, globalns, globalns)


def get_path_param_names(path: str) -> set[str]:
    """turns path string like /foo/{var}/path/{int:another}/end to set {'var', 'another'}"""
    return {item.strip("{}").split(":")[-1] for item in re.findall("{[^}]*}", path)}


def is_async(callable: Callable[..., Any]) -> bool:
    # TODO: Drop this condition once support for <= 3.11 is dropped
    if version_info >= (3, 12):
        return inspect.iscoroutinefunction(callable)
    else:
        return asyncio.iscoroutinefunction(callable)  # pragma: no cover


def has_kwargs(func: Callable[..., Any]) -> bool:
    for param in inspect.signature(func, **_STRING_KWARGS).parameters.values():
        if param.kind == param.VAR_KEYWORD:
            return True
    return False


def get_args_names(func: Callable[..., Any]) -> list[str]:
    "returns list of function argument names"
    return list(inspect.signature(func, **_STRING_KWARGS).parameters.keys())


class UUIDStrConverter(UUIDConverter):
    """Return a path converted UUID as a str instead of the standard UUID"""

    def to_python(self, value: str) -> str:  # type: ignore
        return value  # return string value instead of UUID


register_converter(UUIDStrConverter, "uuidstr")
