import pytest
from django.urls import reverse


@pytest.mark.parametrize(
    "view_name, path",
    [
        ("foobar", "/api/v3/foobar"),
        ("post_foobar", "/api/v3/foobar"),
        ("foobar_put", "/api/v3/foobar"),
    ],
)
def test_reverse(view_name, path):
    assert reverse(f"api-3.0.0:{view_name}") == path


@pytest.mark.parametrize(
    "method, view_name",
    [
        ("get", "api-3.0.0:foobar"),
        ("post", "api-3.0.0:post_foobar"),
        ("put", "api-3.0.0:foobar_put"),
    ],
)
def test_resolver_match_names_the_called_operation(client, method, view_name):
    response = getattr(client, method)("/api/v3/foobar")
    assert response.status_code == 200
    match = response.wsgi_request.resolver_match
    assert match.view_name == view_name
    assert match.url_name == view_name.split(":")[1]
