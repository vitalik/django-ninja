import inspect
from functools import partial
from typing import TYPE_CHECKING, Any, Callable, Optional, Sequence

from asgiref.sync import async_to_sync
from django.http import HttpRequest, HttpResponse
from django.urls import path

from ninja.constants import NOT_SET
from ninja.errors import AuthenticationError
from ninja.utils import is_async_callable

from .views import default_home, openapi_json, openapi_view

if TYPE_CHECKING:
    from ninja import NinjaAPI  # pragma: no cover

__all__ = ["get_openapi_urls", "get_root_url"]


def _run_auth_callbacks(
    request: HttpRequest, api: "NinjaAPI", callbacks: Sequence[Callable[..., Any]]
) -> Optional[HttpResponse]:
    """Runs the given auth callbacks the same way operations do."""
    for callback in callbacks:
        try:
            if is_async_callable(callback):
                result = callback(request)
                if inspect.iscoroutine(result):
                    result = async_to_sync(_await_coroutine)(result)
            else:
                result = callback(request)
        except Exception as exc:
            return api.on_exception(request, exc)
        if result:
            request.auth = result  # type: ignore[attr-defined]
            return None
    return api.on_exception(request, AuthenticationError())


async def _await_coroutine(coroutine: Any) -> Any:
    return await coroutine


def _auth_protected_view(
    view: Callable[..., HttpResponse], api: "NinjaAPI"
) -> Callable[..., HttpResponse]:
    """Wraps a docs/openapi view with the API auth callbacks when ``docs_auth`` is set."""
    if api.docs_auth is True:
        callbacks = api.auth or []
    elif callable(api.docs_auth):
        callbacks = [api.docs_auth]
    else:
        callbacks = list(api.docs_auth or [])

    def protected(request: HttpRequest, **kwargs: Any) -> HttpResponse:
        error = _run_auth_callbacks(request, api, callbacks)
        if error is not None:
            return error
        return view(request, **kwargs)

    return protected


def get_openapi_urls(api: "NinjaAPI") -> list[Any]:
    result = []

    if api.openapi_url:
        view = partial(openapi_json, api=api)
        if api.docs_auth is not NOT_SET:
            view = _auth_protected_view(view, api)
        if api.docs_decorator:
            view = api.docs_decorator(view)  # type: ignore
        result.append(
            path(api.openapi_url.lstrip("/"), view, name="openapi-json"),
        )

        assert api.openapi_url != api.docs_url, (
            "Please use different urls for openapi_url and docs_url"
        )

        if api.docs_url:
            view = partial(openapi_view, api=api)
            if api.docs_auth is not NOT_SET:
                view = _auth_protected_view(view, api)
            if api.docs_decorator:
                view = api.docs_decorator(view)  # type: ignore
            result.append(
                path(api.docs_url.lstrip("/"), view, name="openapi-view"),
            )

    return result


def get_root_url(api: "NinjaAPI") -> Any:
    return path("", partial(default_home, api=api), name="api-root")
