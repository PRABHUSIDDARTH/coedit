import uuid

from tests.conftest import World


async def _add_files(world: World, n: int) -> None:
    for i in range(n):
        resp = await world.owner.post(
            f"/api/workspaces/{world.workspace_id}/files", json={"name": f"f{i:03}", "kind": "doc"}
        )
        assert resp.status_code == 201, resp.text


async def _page(world: World, **params):
    resp = await world.viewer.get(f"/api/workspaces/{world.workspace_id}/tree", params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_pages_cover_every_file_once_and_folders_come_first_only(world: World) -> None:
    await _add_files(world, 11)  # plus the fixture's "Notes": 12 files
    seen: list[str] = []
    after = None
    pages = 0
    while True:
        page = await _page(world, limit=5, **({"after": after} if after else {}))
        pages += 1
        assert (len(page["folders"]) > 0) == (pages == 1)
        assert len(page["files"]) <= 5
        seen += [f["id"] for f in page["files"]]
        after = page["next_after"]
        if after is None:
            break
    assert pages == 3
    assert len(seen) == len(set(seen)) == 12
    assert seen == sorted(seen)  # keyset order is by id


async def test_a_workspace_that_fits_is_one_page(world: World) -> None:
    page = await _page(world)
    assert page["next_after"] is None and len(page["files"]) == 1 and len(page["folders"]) == 1


async def test_exact_fit_has_no_phantom_next_page(world: World) -> None:
    await _add_files(world, 4)  # 5 files
    assert (await _page(world, limit=5))["next_after"] is None


async def test_deleted_files_and_other_workspaces_are_not_paged_in(world: World) -> None:
    resp = await world.owner.delete(f"/api/files/{world.file_id}")
    assert resp.status_code in (200, 204), resp.text
    assert (await _page(world))["files"] == []


async def test_limit_is_bounded_and_an_unknown_cursor_is_just_empty(world: World) -> None:
    resp = await world.viewer.get(f"/api/workspaces/{world.workspace_id}/tree", params={"limit": 0})
    assert resp.status_code == 422
    resp = await world.viewer.get(
        f"/api/workspaces/{world.workspace_id}/tree", params={"limit": 5001}
    )
    assert resp.status_code == 422
    page = await _page(world, after=str(uuid.UUID(int=2**128 - 1)))
    assert page["files"] == [] and page["folders"] == [] and page["next_after"] is None


async def test_outsiders_still_get_404(world: World) -> None:
    resp = await world.outsider.get(f"/api/workspaces/{world.workspace_id}/tree")
    assert resp.status_code == 404
