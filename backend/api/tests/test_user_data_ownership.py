"""Tests for owner-scoped bookmark/folder references and boolean parsing.

Covers notes/security/13-bookmark-folder-ownership.md:
- A user cannot parent or attach onto another user's folder (IDOR).
- Folder parenting rejects self/descendant cycles.
- is_public / is_favorite accept only booleans ("false" does not publish).
- Bulk move only touches the caller's bookmarks and folders.
"""

import pytest
from rest_framework.test import APIClient

from users.models import Bookmark, BookmarkFolder


@pytest.fixture
def user_a(db):
    from conftest import UserFactory

    return UserFactory()


@pytest.fixture
def user_b(db):
    from conftest import UserFactory

    return UserFactory()


@pytest.fixture
def client_a(user_a):
    client = APIClient()
    client.force_authenticate(user=user_a)
    return client


@pytest.fixture
def folder_a(user_a):
    return BookmarkFolder.objects.create(user=user_a, name="A root")


@pytest.fixture
def folder_b(user_b):
    return BookmarkFolder.objects.create(user=user_b, name="B private")


@pytest.fixture
def bookmark_a(user_a, folder_a):
    return Bookmark.objects.create(
        user=user_a, title="A bookmark", url="/x", folder=folder_a
    )


@pytest.fixture
def bookmark_b(user_b, folder_b):
    return Bookmark.objects.create(
        user=user_b, title="B bookmark", url="/y", folder=folder_b
    )


class TestFolderOwnership:
    def test_cannot_create_folder_under_other_users_folder(self, client_a, folder_b):
        resp = client_a.post(
            "/api/user-data/folders/",
            {"name": "stolen", "parent_id": folder_b.id},
            format="json",
        )
        assert resp.status_code == 404
        assert not BookmarkFolder.objects.filter(name="stolen").exists()

    def test_cannot_patch_folder_parent_to_other_users_folder(
        self, client_a, folder_a, folder_b
    ):
        resp = client_a.patch(
            f"/api/user-data/{folder_a.id}/folders/",
            {"parent_id": folder_b.id},
            format="json",
        )
        assert resp.status_code == 404
        folder_a.refresh_from_db()
        assert folder_a.parent_id is None

    def test_can_clear_parent(self, client_a, user_a, folder_a):
        child = BookmarkFolder.objects.create(
            user=user_a, name="child", parent=folder_a
        )
        resp = client_a.patch(
            f"/api/user-data/{child.id}/folders/",
            {"parent_id": None},
            format="json",
        )
        assert resp.status_code == 200
        child.refresh_from_db()
        assert child.parent_id is None


class TestFolderCycles:
    def test_rejects_self_parent(self, client_a, folder_a):
        resp = client_a.patch(
            f"/api/user-data/{folder_a.id}/folders/",
            {"parent_id": folder_a.id},
            format="json",
        )
        assert resp.status_code == 400
        folder_a.refresh_from_db()
        assert folder_a.parent_id is None

    def test_rejects_descendant_parent(self, client_a, user_a, folder_a):
        child = BookmarkFolder.objects.create(
            user=user_a, name="child", parent=folder_a
        )
        grandchild = BookmarkFolder.objects.create(
            user=user_a, name="grandchild", parent=child
        )
        resp = client_a.patch(
            f"/api/user-data/{folder_a.id}/folders/",
            {"parent_id": grandchild.id},
            format="json",
        )
        assert resp.status_code == 400
        folder_a.refresh_from_db()
        assert folder_a.parent_id is None


class TestBookmarkOwnership:
    def test_cannot_create_bookmark_in_other_users_folder(self, client_a, folder_b):
        resp = client_a.post(
            "/api/user-data/bookmarks/",
            {"title": "x", "url": "/x", "folder_id": folder_b.id},
            format="json",
        )
        assert resp.status_code == 404
        assert not Bookmark.objects.filter(title="x").exists()

    def test_cannot_patch_bookmark_to_other_users_folder(
        self, client_a, bookmark_a, folder_a, folder_b
    ):
        resp = client_a.patch(
            f"/api/user-data/{bookmark_a.id}/bookmarks/",
            {"folder_id": folder_b.id},
            format="json",
        )
        assert resp.status_code == 404
        bookmark_a.refresh_from_db()
        assert bookmark_a.folder_id == folder_a.id


class TestBooleanParsing:
    def test_folder_string_false_stays_private(self, client_a, folder_a):
        resp = client_a.patch(
            f"/api/user-data/{folder_a.id}/folders/",
            {"is_public": "false"},
            format="json",
        )
        assert resp.status_code == 200
        folder_a.refresh_from_db()
        assert folder_a.is_public is False
        assert folder_a.public_slug is None

    def test_folder_invalid_bool_rejected(self, client_a, folder_a):
        resp = client_a.patch(
            f"/api/user-data/{folder_a.id}/folders/",
            {"is_public": "yes"},
            format="json",
        )
        assert resp.status_code == 400
        folder_a.refresh_from_db()
        assert folder_a.is_public is False

    def test_bookmark_string_false_stays_private(self, client_a, bookmark_a):
        resp = client_a.patch(
            f"/api/user-data/{bookmark_a.id}/bookmarks/",
            {"is_public": "false"},
            format="json",
        )
        assert resp.status_code == 200
        bookmark_a.refresh_from_db()
        assert bookmark_a.is_public is False
        assert bookmark_a.public_slug is None

    def test_bookmark_invalid_bool_rejected(self, client_a, bookmark_a):
        resp = client_a.patch(
            f"/api/user-data/{bookmark_a.id}/bookmarks/",
            {"is_public": "sure"},
            format="json",
        )
        assert resp.status_code == 400
        bookmark_a.refresh_from_db()
        assert bookmark_a.is_public is False

    def test_bookmark_create_string_false_is_favorite_false(self, client_a):
        resp = client_a.post(
            "/api/user-data/bookmarks/",
            {"title": "fav", "url": "/fav", "is_favorite": "false"},
            format="json",
        )
        assert resp.status_code == 201
        assert Bookmark.objects.get(pk=resp.data["id"]).is_favorite is False

    def test_bookmark_true_string_publishes_ok(self, client_a, bookmark_a):
        resp = client_a.patch(
            f"/api/user-data/{bookmark_a.id}/bookmarks/",
            {"is_public": "true"},
            format="json",
        )
        assert resp.status_code == 200
        bookmark_a.refresh_from_db()
        assert bookmark_a.is_public is True
        assert bookmark_a.public_slug is not None


class TestBulkMoveOwnership:
    def test_cannot_move_into_other_users_folder(
        self, client_a, bookmark_a, folder_a, folder_b
    ):
        resp = client_a.post(
            "/api/user-data/bookmarks/bulk-move/",
            {"bookmark_ids": [bookmark_a.id], "folder_id": folder_b.id},
            format="json",
        )
        assert resp.status_code == 404
        bookmark_a.refresh_from_db()
        assert bookmark_a.folder_id == folder_a.id

    def test_ignores_other_users_bookmark_ids(
        self, client_a, bookmark_a, bookmark_b, folder_a
    ):
        resp = client_a.post(
            "/api/user-data/bookmarks/bulk-move/",
            {"bookmark_ids": [bookmark_a.id, bookmark_b.id], "folder_id": folder_a.id},
            format="json",
        )
        assert resp.status_code == 200
        assert resp.data["moved"] == 1
        bookmark_b.refresh_from_db()
        assert bookmark_b.folder_id != folder_a.id

    def test_can_move_to_root(self, client_a, bookmark_a):
        resp = client_a.post(
            "/api/user-data/bookmarks/bulk-move/",
            {"bookmark_ids": [bookmark_a.id], "folder_id": None},
            format="json",
        )
        assert resp.status_code == 200
        assert resp.data["moved"] == 1
        bookmark_a.refresh_from_db()
        assert bookmark_a.folder_id is None


class TestBookmarkReorder:
    def test_reorders_bookmarks_at_root(self, client_a, user_a):
        first = Bookmark.objects.create(
            user=user_a, title="First", url="/first", sort_order=0
        )
        second = Bookmark.objects.create(
            user=user_a, title="Second", url="/second", sort_order=1
        )

        resp = client_a.post(
            "/api/user-data/bookmarks/reorder/",
            {"folder_id": None, "bookmark_ids": [second.id, first.id]},
            format="json",
        )
        assert resp.status_code == 200

        first.refresh_from_db()
        second.refresh_from_db()
        assert second.sort_order == 0
        assert first.sort_order == 1

        listed = client_a.get("/api/user-data/bookmarks/").json()
        assert [bookmark["id"] for bookmark in listed[:2]] == [second.id, first.id]

    def test_rejects_other_users_bookmarks(self, client_a, bookmark_b):
        resp = client_a.post(
            "/api/user-data/bookmarks/reorder/",
            {"folder_id": None, "bookmark_ids": [bookmark_b.id]},
            format="json",
        )
        assert resp.status_code == 400

    def test_rejects_duplicate_ids(self, client_a, bookmark_a):
        resp = client_a.post(
            "/api/user-data/bookmarks/reorder/",
            {"folder_id": None, "bookmark_ids": [bookmark_a.id, bookmark_a.id]},
            format="json",
        )
        assert resp.status_code == 400
