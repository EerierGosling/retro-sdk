"""Offline regression checks. No account credentials or network access required."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from retro_sdk import Retro
from run_retro import choose_user, comment_on_post, like_status, login_from_har, post_actions, publish_photo, restore_session, save_session


class TerminalTests(unittest.TestCase):
    def test_saved_session_has_private_permissions_and_can_refresh(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.json"
            client = Mock(refresh_token="dummy-refresh")
            save_session(client, path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            restored = Mock()
            self.assertTrue(restore_session(restored, path))
            self.assertEqual(restored.refresh_token, "dummy-refresh")
            restored._refresh_auth_token.assert_called_once_with()

    def test_missing_session_does_not_refresh(self):
        with tempfile.TemporaryDirectory() as folder:
            client = Mock()
            self.assertFalse(restore_session(client, Path(folder) / "missing.json"))
            client._refresh_auth_token.assert_not_called()

    def test_har_login_exchanges_only_verification_token(self):
        capture = {"log": {"entries": [{
            "request": {"url": "https://us-central1-retro-media.cloudfunctions.net/verifyCodeV2"},
            "response": {"status": 200, "content": {"text": json.dumps({"result": {"token": "dummy"}})}},
        }]}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "capture.har"
            path.write_text(json.dumps(capture))
            client = Mock()
            login_from_har(client, path)
        client.get_refresh_token.assert_called_once_with("dummy")

    def test_friend_picker_excludes_pending_requests(self):
        client = Mock()
        client.get_friend_statuses.return_value = [
            {"id": "friend", "status": "accepted", "hasReceivedKey": True},
            {"id": "pending", "status": "inboundRequestPending"},
        ]
        client.get_user.return_value = {"username": "example"}
        with patch("builtins.input", return_value="1"), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(choose_user(client), "friend")
        self.assertIn("Friends (1)", output.getvalue())
        self.assertIn("[you have their key]", output.getvalue())
        client.get_user.assert_called_once_with("friend")

    def test_canceling_comment_does_not_write(self):
        client = Mock()
        with patch("builtins.input", side_effect=["hello", "cancel"]), contextlib.redirect_stdout(io.StringIO()):
            comment_on_post(client, "owner", "2026_49", {"id": "post"}, 1)
        client.post_comment.assert_not_called()

    def test_unlike_targets_selected_post(self):
        client = Mock()
        liked = {"b"}
        with patch("builtins.input", side_effect=["2", "u", "", ""]), contextlib.redirect_stdout(io.StringIO()):
            post_actions(client, "owner", "2026_49", [{"id": "a"}, {"id": "b"}], liked)
        client.unlike_media.assert_called_once_with("owner", "b")
        client.like_media.assert_not_called()
        self.assertEqual(liked, set())

    def test_like_status_distinguishes_unknown_from_not_liked(self):
        item = {"id": "post"}
        self.assertEqual(like_status(item, None), "Like status unavailable")
        self.assertEqual(like_status(item, set()), "Not liked by you")
        self.assertEqual(like_status(item, {"post"}), "Liked by you")

    def test_selecting_posts_then_actions_preserves_target(self):
        client = Mock()
        liked = set()
        with patch("builtins.input", side_effect=["2", "l", "", "1", "c", "hello", "SEND", "", ""]), contextlib.redirect_stdout(io.StringIO()):
            post_actions(client, "owner", "2026_49", [{"id": "a"}, {"id": "b"}], liked)
        client.like_media.assert_called_once_with("owner", "b", "2026_49")
        client.post_comment.assert_called_once_with("owner", "a", "2026_49", "hello")
        self.assertEqual(liked, {"b"})

    def test_upload_is_disabled(self):
        client = Mock()
        with patch("builtins.input") as prompt, contextlib.redirect_stdout(io.StringIO()):
            publish_photo(client)
        client.upload_media.assert_not_called()
        prompt.assert_not_called()


class ClientFeatureTests(unittest.TestCase):
    def test_liked_ids_filters_requested_week(self):
        client = Retro()
        db = Mock()
        query = db.collection.return_value.document.return_value.collection.return_value.where.return_value
        query.stream.return_value = [
            Mock(to_dict=lambda: {"targetMediaWeekId": "2026_49", "targetMediaId": "a"}),
            Mock(to_dict=lambda: {"targetMediaWeekId": "2026_48", "targetMediaId": "b"}),
        ]
        with patch.object(client, "get_current_user_id", return_value="me"), patch.object(client, "_get_firestore_client", return_value=db):
            self.assertEqual(client.get_liked_media_ids("owner", "2026_49"), {"a"})
        field_filter = db.collection.return_value.document.return_value.collection.return_value.where.call_args.kwargs["filter"]
        self.assertEqual(field_filter.field_path, "uid")
        self.assertEqual(field_filter.value, "me")

if __name__ == "__main__":
    unittest.main()
