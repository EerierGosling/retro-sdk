"""Offline SDK regression checks."""
import contextlib
import io
import unittest
from unittest.mock import Mock, patch
from google.api_core.exceptions import AlreadyExists, PermissionDenied
from retro_sdk import Retro


class ClientTests(unittest.TestCase):
    def test_custom_token_exchange_keeps_identity_token_private(self):
        client = Retro()
        with patch("retro_sdk.client.requests.post") as post, contextlib.redirect_stdout(io.StringIO()) as output:
            post.return_value.json.return_value = {"refreshToken": "dummy-refresh", "idToken": "dummy-identity"}
            client.get_refresh_token("dummy-custom")
        self.assertEqual(client.auth_token, "dummy-identity")
        self.assertEqual(output.getvalue(), "")

    def test_like_creates_before_read_and_preserves_existing_record(self):
        for exists in (False, True):
            with self.subTest(exists=exists):
                client = Retro()
                db = Mock()
                user = db.collection.return_value.document.return_value
                ref = user.collection.return_value.document.return_value
                target = ref.collection.return_value.document.return_value.get.return_value
                target.exists = True
                target.to_dict.return_value = {"fullSizeURL": "https://example.com/photo"}
                expected = {"uid": "me", "targetMediaId": "post", "targetMediaWeekId": "2026_49", "targetMediaCreatorId": "owner"}
                events = []

                def create(data):
                    events.append("create")
                    if exists:
                        raise AlreadyExists("dummy")

                def read():
                    events.append("read")
                    return Mock(exists=True, to_dict=lambda: expected)

                ref.create.side_effect = create
                ref.get.side_effect = read
                with patch.object(client, "get_current_user_id", return_value="me"), patch.object(client, "_get_firestore_client", return_value=db):
                    client.like_media("owner", "post", "2026_49")
                self.assertEqual(events, ["create", "read"])
                ref.set.assert_not_called()

    def test_unlike_reports_denial_without_reading_absent_record(self):
        client = Retro()
        db = Mock()
        ref = db.collection.return_value.document.return_value.collection.return_value.document.return_value
        ref.delete.side_effect = PermissionDenied("dummy")
        with patch.object(client, "get_current_user_id", return_value="me"), patch.object(client, "_get_firestore_client", return_value=db):
            with self.assertRaisesRegex(RuntimeError, "rejected removing"):
                client.unlike_media("owner", "post")
        ref.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
