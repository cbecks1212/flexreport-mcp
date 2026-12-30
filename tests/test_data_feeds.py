"""Password-protected data feeds (FR-071): apply_dataset_password, save_user_dataset's
optional password, and get_user_dataset_file on a protected feed."""

import json
from types import SimpleNamespace

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from tools.data_feeds import apply_dataset_password, get_user_dataset_file, save_user_dataset

pytestmark = pytest.mark.anyio

SECRET = "correct horse battery"


def ctx():
    headers = httpx.Headers({"authorization": "Bearer test-token"})
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers=headers)))


def test_password_inputs_advertise_the_pattern(tools):
    for name in ("apply_dataset_password", "save_user_dataset"):
        prop = tools[name].inputSchema["properties"]["password"]
        assert prop["pattern"] == r"^[ -~]{8,72}$"
        assert prop["writeOnly"] is True
    assert "password" in tools["apply_dataset_password"].inputSchema["required"]
    assert "password" not in tools["save_user_dataset"].inputSchema.get("required", [])


async def test_apply_sends_patch_with_name_in_query_and_password_in_body(backend):
    backend.handler = lambda r: httpx.Response(
        200, json={"msg": "Password set on dataset feed1", "dataset_id": 7, "password_protected": True})
    result = await apply_dataset_password(ctx(), "feed1", SECRET)
    (request,) = backend.requests
    assert request.method == "PATCH"
    assert request.url.path == "/apply-dataset-password"
    assert request.url.params["dataset_name"] == "feed1"
    assert SECRET not in str(request.url)
    assert json.loads(request.content) == {"password": SECRET}
    assert result["password_protected"] is True


async def test_apply_error_never_echoes_the_password(backend):
    detail = {"detail": [{"type": "string_pattern_mismatch", "loc": ["body", "password"],
                          "msg": "String should match pattern", "input": SECRET}]}
    backend.handler = lambda r: httpx.Response(422, json=detail)
    with pytest.raises(ToolError) as e:
        await apply_dataset_password(ctx(), "feed1", SECRET)
    assert "422" in str(e.value)
    assert SECRET not in str(e.value)


@pytest.mark.parametrize("bad", ["short", "x" * 73, "pässwörd-long"])
async def test_apply_rejects_invalid_password_without_calling_or_echoing(backend, bad):
    with pytest.raises(ToolError) as e:
        await apply_dataset_password(ctx(), "feed1", bad)
    assert bad not in str(e.value)
    assert backend.requests == []


_SAVED = {"dataset_name": "feed1", "task_name": "ds:a@b.c:feed1", "cron": "0 9 * * *", "format": "rss",
          "date_mode": "rolling", "schema": [], "latest_url": "http://backend.invalid/feeds/abc/latest"}


async def test_save_sends_password_only_when_given(backend):
    backend.handler = lambda r: httpx.Response(200, json=_SAVED)
    args = dict(draft_id="d1", query_token="t", dataset_name="feed1", date_mode="rolling", cron="0 9 * * *")
    await save_user_dataset(ctx(), **args)
    await save_user_dataset(ctx(), **args, password=SECRET)
    first, second = (json.loads(r.content) for r in backend.requests)
    assert "password" not in first
    assert second["password"] == SECRET


async def test_protected_feed_reads_newest_presigned_file_not_latest_url(backend):
    listing = {"count": 1, "datasets": [{
        "name": "feed1", "file_format": "json", "password_protected": True,
        "latest_url": "http://backend.invalid/feeds/abc/latest",
        "files": [
            {"run_date": "2026-01-01", "published_at": "2026-01-01T10:00:00Z", "url": "http://s3.invalid/old.json"},
            {"run_date": "2026-01-02", "published_at": "2026-01-02T10:00:00Z", "url": "http://s3.invalid/new.json"},
        ],
    }]}

    def handler(request):
        if request.url.path == "/list-user-datasets":
            return httpx.Response(200, json=listing)
        if str(request.url) == "http://s3.invalid/new.json":
            return httpx.Response(200, json=[{"a": 1, "published_at": "2026-01-02T10:00:00Z"}])
        return httpx.Response(401)

    backend.handler = handler
    result = json.loads((await get_user_dataset_file(ctx(), "feed1")).text)
    assert [str(r.url) for r in backend.requests][-1] == "http://s3.invalid/new.json"
    assert result["rows"] == [{"a": 1, "published_at": "2026-01-02T10:00:00Z"}]
    assert result["version"] == "latest"
