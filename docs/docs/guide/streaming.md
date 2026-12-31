# Streaming Responses (SSE & JSONL)

A regular operation builds its whole response and sends it at once. A
*streaming* operation sends it piece by piece while the view is still running —
useful for progress updates, live notifications, LLM output, or exports too
large to hold in memory.

To stream, wrap the item schema in a stream format in `response=` and `yield`
items from the view instead of returning them. **Django Ninja** ships two
formats:

| Format | Media type | Use it for |
|---|---|---|
| `SSE[Item]` | `text/event-stream` | [Server-Sent Events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events) — pushing events to a browser's `EventSource` |
| `JSONL[Item]` | `application/jsonl` | [JSON Lines](https://jsonlines.org/) — one JSON document per line, for scripts and other services |

## Server-Sent Events

```python hl_lines="3 13 16"
import asyncio
from ninja import NinjaAPI, Schema
from ninja.streaming import SSE

api = NinjaAPI()


class Progress(Schema):
    step: int
    message: str


@api.get("/progress", response=SSE[Progress])
async def progress(request):
    for step in range(1, 4):
        yield {"step": step, "message": f"Step {step} done"}
        await asyncio.sleep(1)
```

Each yielded item becomes one event, sent as soon as it's produced:

```
data: {"step": 1, "message": "Step 1 done"}

data: {"step": 2, "message": "Step 2 done"}

data: {"step": 3, "message": "Step 3 done"}

```

The response has `Content-Type: text/event-stream`, plus `Cache-Control: no-cache`
and `X-Accel-Buffering: no` so that caches and nginx pass events through
instead of holding them back.

Every item goes through the item schema exactly like a regular
[response](responses.md): you can yield a dict, a `Schema` instance or a Django
model instance, it's validated and serialized one item at a time, and
`by_alias`, `exclude_unset`, `exclude_defaults` and `exclude_none` apply. The
item type doesn't have to be a schema — `SSE[str]` or `SSE[dict]` work too.

### Reading the stream in a browser

```js
const source = new EventSource("/api/progress");

source.onmessage = (event) => {
  const progress = JSON.parse(event.data);
  console.log(progress.step, progress.message);
  if (progress.step === 3) {
    source.close();
  }
};
```

Two things about `EventSource` shape how you design the endpoint:

- **It reconnects automatically.** When your generator finishes and the
  connection closes, the browser calls the endpoint again. Either keep the
  stream open for as long as the client should listen, or have the client call
  `source.close()` when it has what it needs, as above.
- **It only sends `GET` requests and can't set headers.** Header-based
  [authentication](authentication.md) such as `HttpBearer` can't be used with
  it; cookie/session authentication works. Clients that read the stream with
  `fetch()` don't have this restriction.

### What an event contains

`SSE` writes only the `data:` field. It doesn't write `event:`, `id:` or
`retry:`, so named events (`source.addEventListener("name", ...)`) and
resuming with `Last-Event-ID` aren't available out of the box. To tell event
kinds apart, put a field for it in the item schema — or define a
[custom format](#custom-stream-formats).

## JSON Lines

`JSONL` works the same way and writes each item as a line of JSON. It's a good
fit for large exports, because rows are serialized and sent one at a time
instead of being collected into one big list first:

```python hl_lines="1 9 12"
from ninja.streaming import JSONL


class ItemOut(Schema):
    id: int
    name: str


@api.get("/items/export", response=JSONL[ItemOut])
def export_items(request):
    for item in Item.objects.iterator():
        yield item
```

```
{"id": 1, "name": "Plumbus"}
{"id": 2, "name": "Portal gun"}
```

## Sync or async: match your server

Streaming views can be `def` or `async def` generators, but only the
combination that matches how the project is served is actually streamed:

| | WSGI (gunicorn, uWSGI, ...) | ASGI (uvicorn, daphne, ...) |
|---|---|---|
| `def` view | streamed | **buffered** |
| `async def` view | **buffered** | streamed |

*Buffered* means Django runs the generator to the end first and then sends
everything at once — the client receives nothing until the last item was
produced, and an endless stream never delivers anything. Django emits a
`StreamingHttpResponse must consume ... iterators` warning when this happens.

For long-lived streams such as SSE, prefer `async def` under ASGI: on WSGI
every open stream occupies a worker for as long as it lasts. On Django older
than 4.2, `async def` streams are always buffered. See [Async
Support](async.md) for running under ASGI.

When a client disconnects from an `async def` stream, the generator is
cancelled at its current `await`. Use `try` / `finally` to release anything it
holds:

```python hl_lines="4 7 8"
@api.get("/notifications/{channel}", response=SSE[Notification])
async def notifications(request, channel: str):
    subscription = await subscribe(channel)
    try:
        async for notification in subscription:
            yield notification
    finally:
        await subscription.close()
```

## Parameters, authentication and errors

A streaming operation takes path, query and body parameters and the `auth=` and
`throttle=` arguments like any other operation, on any HTTP method. All of them
are checked **before** the stream starts, so a failure produces the normal
`401`, `422` or `429` JSON response instead of a stream.

The view's own code is different: it starts running only once the response is
being sent, with the `200` status already on its way. That has two
consequences.

**Errors inside the view can't become error responses.** An exception raised in
a generator view — an `HttpError` on its very first line included — doesn't go
through the [exception handlers](errors.md). The same goes for an item that
fails validation. The stream is cut off at that point and the exception ends
up in the server log.

In a `def` view you can run checks while a proper error response is still
possible by doing them in a regular function that *returns* a generator:

```python hl_lines="3 4 10"
@api.get("/jobs/{job_id}/log", response=JSONL[LogLine])
def job_log(request, job_id: int):
    # not a generator: runs before the response starts, so this is a real 404
    job = get_object_or_404(Job, id=job_id)

    def lines():
        for line in job.read_log():
            yield line

    return lines()
```

`async def` views have to be generators themselves, so keep their up-front
checks in authentication and parameter validation.

**Headers and cookies set on `response` don't reach the client.** The
[`response: HttpResponse` argument](temporal-response.md) is applied only after
the last item, when the headers are long gone. (The [test client](#testing)
reads the whole stream first, so it does show them — a real client won't.) To
add a header to a stream, put it in the format's `response_headers()`, as shown
in [Custom stream formats](#custom-stream-formats).

## Testing

`TestClient` and `TestAsyncClient` consume the whole stream and give it to you
as `response.content`:

```python
import json
from ninja.testing import TestClient

client = TestClient(api)


def test_export():
    response = client.get("/items/export")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/jsonl"

    items = [json.loads(line) for line in response.content.decode().splitlines()]
    assert items[0] == {"id": 1, "name": "Plumbus"}
```

For SSE, split the body on the blank line between events and strip the
`data: ` prefix:

```python
import pytest
from ninja.testing import TestAsyncClient

client = TestAsyncClient(api)


@pytest.mark.asyncio
async def test_progress():
    response = await client.get("/progress")
    assert response["Content-Type"] == "text/event-stream"

    events = [
        json.loads(event[len("data: "):])
        for event in response.content.decode().strip().split("\n\n")
    ]
    assert events[0] == {"step": 1, "message": "Step 1 done"}
```

`response.json()` and `response.data` don't apply to a stream — the body isn't
a single JSON document. See [Testing](testing.md) for the client itself.

## OpenAPI schema

Streaming operations are documented under the format's media type, with the
item schema describing one element of the stream. For `SSE` the item schema is
nested under a `data` property:

```json
"responses": {
  "200": {
    "description": "OK",
    "content": {
      "text/event-stream": {
        "schema": {
          "type": "object",
          "properties": {"data": {"$ref": "#/components/schemas/Progress"}},
          "description": "SSE event with JSON data payload"
        }
      }
    }
  }
}
```

For `JSONL`, `application/jsonl` maps directly to the item schema.

## Custom stream formats

Both built-in formats are subclasses of `StreamFormat`, and you can write your
own. A format is a class with:

- `media_type` — the response `Content-Type`.
- `format_chunk(data)` — receives one item, already validated and serialized
  to a JSON string, and returns the text to send for it.
- `response_headers()` *(optional)* — extra headers for the response.
- `openapi_content_schema(item_schema)` *(optional)* — the `content` entry for
  the OpenAPI schema; by default `{media_type: {"schema": item_schema}}`.

For example, a format for clients that expect the `application/x-ndjson`
media type:

```python hl_lines="1 4 5 8 9 12"
from ninja.streaming import StreamFormat


class NDJSON(StreamFormat):
    media_type = "application/x-ndjson"

    @classmethod
    def format_chunk(cls, data: str) -> str:
        return data + "\n"


@api.get("/items/export", response=NDJSON[ItemOut])
def export_items(request):
    for item in Item.objects.iterator():
        yield item
```

Subclassing `SSE` is the way to change what an event looks like or which
headers go with it. This one sends named events and an extra header:

```python hl_lines="4 7 11 14"
from ninja.streaming import SSE


class ProgressEvents(SSE):
    @classmethod
    def format_chunk(cls, data: str) -> str:
        return f"event: progress\ndata: {data}\n\n"

    @classmethod
    def response_headers(cls) -> dict[str, str]:
        return {**super().response_headers(), "X-Stream": "progress"}


@api.get("/progress", response=ProgressEvents[Progress])
async def progress(request):
    ...
```

In the browser these arrive at
`source.addEventListener("progress", ...)` rather than `onmessage`.

## Related

- [Responses](responses.md) — non-streaming responses and the `response=`
  argument in general.
- [Async Support](async.md) — `async def` operations and running under ASGI.
- [Testing](testing.md) — `TestClient` and `TestAsyncClient`.
- To stream something that isn't a sequence of JSON items — a file download,
  say — return Django's own `StreamingHttpResponse` or `FileResponse`; see
  [Returning a Django `HttpResponse`](responses.md#returning-a-django-httpresponse).
