import io
import base64
import json
import time
import uuid
import urllib.parse
import requests
from datetime import datetime
from PIL import Image
from google.oauth2.credentials import Credentials
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from google.api_core.exceptions import AlreadyExists, PermissionDenied

class Retro:
    """A client for interacting with the Retro API."""

    def __init__(self, refresh_token=None) -> None:
        """
        Initializes the Retro client.
        
        If `refresh_token` is provided, the client will use the account associated with that refresh token.
        """
        self.refresh_token = refresh_token
        self.auth_token = None
        self.web_api_key = "AIzaSyDVXcY0s4ZeREh43EYzsHqbEWcCJ6Ism5w"
        if refresh_token:
            self._refresh_auth_token()

    def _refresh_auth_token(self) -> None:
        """Refreshes the auth token using the refresh token."""
        url = f"https://securetoken.googleapis.com/v1/token?key={self.web_api_key}"
        payload = {"grantType": "refresh_token", "refreshToken": self.refresh_token}
        r = requests.post(url, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        self.auth_token = r.json().get("access_token")

    def get_auth_token(self) -> str | None:
        """Returns the current auth token, refreshing it if necessary."""
        if not self.auth_token:
            return None
        payload = self.auth_token.split(".")[1]
        payload += "=" * (4 - len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        if claims["exp"] < time.time():
            self._refresh_auth_token()
        return self.auth_token

    def get_auth_header(self) -> dict[str, str]:
        """Returns the authorization header for authenticated requests."""
        return {"Authorization": f"Firebase {self.get_auth_token()}"}

    def get_refresh_token(self, token, verbose=False) ->  None | dict:
        """
        Exchanges an ID token for a refresh token.
        
        Returns the refresh token string. If `verbose=True`, returns the full response from the server.
        """
        url = f"https://www.googleapis.com/identitytoolkit/v3/relyingparty/verifyCustomToken?key={self.web_api_key}"
        headers = {"content-type": "application/json"}
        payload = {"token": token, "returnSecureToken": True}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        r_json = r.json()
        self.refresh_token = r_json["refreshToken"]
        self.auth_token = r_json["idToken"]
        if not verbose:
            return
        return r_json
    
    def send_code(self, phone_number, custom_data=None, verbose=False) -> None | dict: # https://us-central1-retro-media.cloudfunctions.net/sendCode was removed - v2 is the only one left
        """
        Phone number must be in international format (e.g `+18556254225`).
        
        `custom_data` can be used to send additional data to the server. Requests from the app follow this format:
        
        ```
        {
            "data": {
                "deviceId": str,            
                "appVersion": str,
                "phoneNumber": str,
                "platform": str,
                "osVersion": str,
                "dispatchId": str,
                "deviceModel": str
            }
        }
        ```

        If `verbose=True`, returns the full response from the server which is in the format:
        ```
        {
            "result": {
                "authenticationUuid": str
            }
        }
        ```
        `authenticationUuid` was used in the previous `/verifyCode` endpoint and is no longer used in the new `/verifyCodeV2` endpoint - replaced by `phoneNumber`.
        
        """

        url = "https://us-central1-retro-media.cloudfunctions.net/sendCodeV2"
        headers = {"content-type": "application/json"}
        if custom_data==None:
            payload = {
                    "data": {
                        "phoneNumber": phone_number
                    }
                }
        else:
            payload = custom_data

        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        r_json = r.json()
        self.phone_number = phone_number
        if verbose:
            return r_json
    
    def verify_code(self, code, phone_number=None, verbose=False) -> bool | dict: # https://us-central1-retro-media.cloudfunctions.net/verifyCode was removed - v2 is the only one left
        """
        Verifies the code sent to the user's phone number. Adds the authentication token to the client if successful. Returns `True` if the code was correct, `False` otherwise.

        Uses the last phone number from `send_code` by default, but if `phone_number` is provided, it will use that instead.

        If `verbose=True`, returns the full response from the server which is in the format:
        ```
        {
            'kind': str,          # e.g. 'identitytoolkit#VerifyCustomTokenResponse'
            'idToken': str,
            'refreshToken': str,
            'expiresIn': str,     # e.g. '3600'
            'isNewUser': bool
        }
        ```
        """
        url = "https://us-central1-retro-media.cloudfunctions.net/verifyCodeV2"
        headers = {"content-type": "application/json"}
        payload = {"data": {"phoneNumber": phone_number if phone_number else self.phone_number, "code": code}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        r_json = r.json()
        self.auth_token = r_json["result"]["token"]
        self.get_refresh_token(self.auth_token)
        if not verbose:
            return True
        return r_json

    def list_profile_photos(self, user_id) -> list[str]:
        """Lists the file names of a user's profile photos."""
        url = "https://firebasestorage.googleapis.com/v0/b/retro-media-multi/o"
        r = requests.get(url, headers=self.get_auth_header(), params={"prefix": f"profilePhotos/{user_id}/", "delimiter": "/"})
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        items = r.json().get("items", [])
        return [item["name"].split("/")[-1] for item in items]

    def download_image(self, storage_path) -> Image.Image:
        """Downloads an image from Firebase Storage and returns it as a PIL Image."""
        encoded = urllib.parse.quote(storage_path, safe="")
        url = f"https://firebasestorage.googleapis.com/v0/b/retro-media-multi/o/{encoded}?alt=media"
        r = requests.get(url, headers=self.get_auth_header())
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        return Image.open(io.BytesIO(r.content))

    def download_profile_photos(self, user_id) -> list[Image.Image]:
        """Downloads all of a user's profile photos and returns them as a list of PIL Images."""
        return [self.download_profile_photo(user_id, f) for f in self.list_profile_photos(user_id)]

    def download_profile_photo(self, user_id, filename) -> Image.Image:
        """Downloads a specific profile photo by filename and returns it as a PIL Image."""
        return self.download_image(f"profilePhotos/{user_id}/{filename}")

    def get_media_metadata(self, user_id, week, filename) -> dict:
        """Gets the metadata for a media file from Firebase Storage."""
        url = f"https://firebasestorage.googleapis.com/v0/b/retro-media-multi/o/media%2F{user_id}%2F{week}%2F{filename}"
        r = requests.get(url, headers=self.get_auth_header())
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        return r.json()

    def list_files_in_folder(self, user_id, week) -> dict:
        """Lists the files in a user's week folder and returns the raw response."""
        url = "https://firebasestorage.googleapis.com/v0/b/retro-media-multi/o"
        r = requests.get(url, headers=self.get_auth_header(), params={"prefix": f"media/{user_id}/{week}/", "delimiter": "/"})
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        return r.json()

    def get_filenames_in_folder(self, user_id, week) -> list[str]:
        """Lists the files in a user's week folder and returns a list of filenames."""
        data = self.list_files_in_folder(user_id, week)
        items = data.get("items", [])
        return [item["name"] for item in items] if items else []

    def download_media_file(self, user_id, week, filename) -> Image.Image:
        """Downloads a media file from Firebase Storage and returns it as a PIL Image."""
        return self.download_image(f"media/{user_id}/{week}/{filename}")
    
    def profile_weeks(self, user_id, verbose=False) -> list | dict:
        """
        Returns a list of weeks (e.g ["2026_01", "2026_02", ...]).
        
        Only returns weeks if `user_id` is the current user or a user that `user_id` has a key for.
        """
        url = "https://us-central1-retro-media.cloudfunctions.net/profileWeeks"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"uid": user_id}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        r_json = r.json()
        if verbose:
            return r_json
        return r_json["result"]
    
    def profile_weeks_v2(self, user_id, verbose=False) -> dict: # only difference between this and v1 is that this returns whether or not the user is new as well
        """
        Returns a list of weeks the user has posted (e.g `["2026_01", "2026_02", ...]`) and whether or not the user is new.
        _Only returns weeks if `user_id` is the current user or a user that `user_id` has a key for._

        Return format:
        ```
        {
            "weeks": list[str],
            "isNew": bool
        }
        ```
        """
        url = "https://us-central1-retro-media.cloudfunctions.net/profileWeeksV2"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"uid": user_id}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        r_json = r.json()
        if verbose:
            return r_json
        return r_json["result"]
    
    def set_username(self, username, verbose=False) -> bool:
        """
        Sets the username for the current user. Returns `True` if successful, `False` otherwise.

        If `verbose=True`, returns the full response from the server.
        """
        url = "https://us-central1-retro-media.cloudfunctions.net/setUsername"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"username": username}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        if not verbose:
            return True
        return r.json()

    def send_friend_request(self, user_id) -> bool:
        """Sends a friend request to the specified user. Returns `True` if successful, `False` otherwise."""
        url = "https://us-central1-retro-media.cloudfunctions.net/requestFriend"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"uid": user_id}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True
    
    def cancel_friend_request(self, user_id) -> bool:
        """Cancels a friend request to the specified user. Returns `True` if successful, `False` otherwise."""
        url = "https://us-central1-retro-media.cloudfunctions.net/cancelFriendRequest"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"uid": user_id}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True
    
    def unfriend(self, user_id) -> bool:
        """Removes a user from the current user's friends list. Returns `True` if successful, `False` otherwise."""
        url = "https://us-central1-retro-media.cloudfunctions.net/unfriend"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"uid": user_id}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True
    
    def get_people_you_may_also_know(self, user_id, verbose=False) -> list | dict:
        """
        Gets a list of people Retro thinks the user may also know. Returns `True` if successful, `False` otherwise.

        If `verbose=True`, returns the full response from the server.
        """
        url = "https://us-central1-retro-media.cloudfunctions.net/getPeopleYouMayAlsoKnow"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"uid": user_id}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        r_json = r.json()
        if not verbose:
            return r_json["result"]["peopleYouMayAlsoKnow"]
        return r_json

    def search_users(self, username, page=0) -> dict:
        """
        Searches for users by username using Algolia. Does not require authentication.

        Return format:
        ```
            {
                "hits": [
                    {
                        "objectID": str,           # user ID
                        "username": str,
                        "fullName": str,
                        "path": str,               # e.g. "users/{userId}"
                        "profilePhotoURL": str,    # Firebase Storage URL (may not exist)
                        "profileThumbHash": str,   # (may not exist)
                        "hasSavedAddress": bool,   # (may not exist)
                        "lastmodified": int,       # unix ms timestamp
                    },
                    ...
                ],
                "nbHits": int,
                "page": int,
                "nbPages": int,
                "hitsPerPage": int,
                "query": str,
            }
        ```
        """
        url = "https://39g8v6v6qe-dsn.algolia.net/1/indexes/users/query"
        headers = {"X-Algolia-API-Key": "574f0e95c4fbfe204867000799037e69", "X-Algolia-Application-Id": "39G8V6V6QE"}
        r = requests.post(url, headers=headers, json={"query": username, "page": page})
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        return r.json()

    def get_user_id(self, username) -> str | None:
        """Get a user ID from a username. Returns `None` if no user is found."""
        results = self.search_users(username)
        hits = results.get("hits", [])
        if not hits or hits[0].get("username", "").lower() != username.lower():
            return None
        return hits[0].get("objectID")

    def create_album(self, name, members=[], cover_font="roslindale", verbose=False) -> str | dict: # albums are called journals in the api
        """
        Creates a new album with the specified name, members, and cover font. Returns the album ID if successful, `None` otherwise.
        
        If `verbose=True`, returns the full response from the server.
        """

        url = "https://us-central1-retro-media.cloudfunctions.net/createJournal"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"name": name, "members": members, "coverFont": cover_font}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            raise
        r_json = r.json()
        if not verbose:
            return r_json["result"]["journalId"]
        return r_json

    def get_current_user_id(self) -> str | None:
        """Returns the current authenticated user's UID decoded from the JWT."""
        token = self.get_auth_token()
        if not token:
            return None
        payload = token.split(".")[1]
        payload += "=" * (4 - len(payload) % 4)
        claims = json.loads(base64.b64decode(payload))
        return claims.get("user_id") or claims.get("sub")

    def get_user(self, user_id=None) -> dict | None:
        """
        Gets a user's profile data from Firestore. Returns `None` if the user does not exist.

        If `user_id` is not provided, gets the current authenticated user's profile data.

        Return format:
        ```
        {
            "id": str,
            "username": str,
            "fullName": str,
            "profilePhotoURL": str,
            "profileThumbHash": str,
            "hasSavedAddress": bool,
        }
        ```
        """
        if not user_id:
            user_id = self.get_current_user_id()

        db = self._get_firestore_client()
        doc = db.collection("users").document(user_id).get()
        if not doc.exists:
            return None
        return {"id": doc.id, **doc.to_dict()}

    def get_friend_statuses(self, filter=None) -> list[dict]:
        """
        Gets all friend statuses, optionally filtered by `filter` of type `FieldFilter`.

        Filter examples:
        - `FieldFilter("status", "==", "accepted")` -> filters to accepted friends
        - `FieldFilter("status", "==", "inboundRequestPending")` -> filters to incoming friend requests
        - `FieldFilter("hasGivenKey", "==", True)` -> filters to friends that the user has given a key to
        - `FieldFilter("hasReceivedKey", "==", True)` -> filters to friends that the user has received a key from

        Return format:
        ```
        [
            {
                "id": str,                       # user ID of the other user
                "status": str,                   # "accepted", "rejected", "inboundRequestPending", or "outboundRequestPending"
                "updatedAt": datetime,
                "requestHidden": bool,           # whether the request was hidden by current user
                "requestSeen": bool,             # whether the request was seen by current user
                "mutualFriendCount": int,        # exists on pending requests
                "mutualIds": list[str],          # exists on pending requests
                "inboundExpiresAt": float,       # optional, unix timestamp
                "coefficient": float,            # optional, exists on accepted friends
                "hasGivenKey": bool,             # optional
                "hasReceivedKey": bool,          # optional
            },
            ...
        ]
        ```
        """
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        results = []
        try:
            ref = db.collection("users").document(uid).collection("friends")
            if filter:
                ref = ref.where(filter=filter)

            for doc in ref.stream():
                results.append({"id": doc.id, **doc.to_dict()})
        except PermissionDenied:
            print("PermissionDenied: friends subcollection")
        return results

    def get_notifications(self, type=None) -> list[dict]:
        """
        Gets activity notifications for the current authenticated user.

        Optionally filter by `type`. Type options are `"comment"`, `"like"`, `"request"`, and `"tag"`.

        Return format:
        ```
        [
            {
                "id": str,
                "uid": str,                  # user ID of whoever triggered the notification
                "text": str,                 # human-readable description
                "createdAt": float,          # unix timestamp (seconds)
                "customRenderType": str,     # optional, e.g. "friendRequest", "systemMessage"
                "deeplink": str,             # optional, e.g. "media?uid=...&weekId=...&mediaId=..."
                "targetMediaURL": str,       # optional
                "targetMediaAuthorId": str,  # optional
                "targetMediaId": str,        # optional
                "targetMediaWeekId": str,    # optional, e.g. "2026_23"
                "targetCommentId": str,      # optional, present on "also commented" and "mentioned" notifications
            },
            ...
        ]
        ```
        """
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        results = []
        try:
            for doc in db.collection("users").document(uid).collection("activityItems").stream():
                results.append({"id": doc.id, **doc.to_dict()})
        except PermissionDenied:
            print("PermissionDenied: activityItems")
        if type is None:
            return results
        filters = {
            "like": lambda n: n.get("text", "").startswith("❤️"),
            "comment": lambda n: n.get("text", "").startswith("Also commented") or n.get("text", "").startswith("Mentioned you"),
            "request": lambda n: n.get("customRenderType") == "friendRequest",
            "tag": lambda n: "tagged you" in n.get("text", ""),
        }
        return [n for n in results if filters.get(type, lambda _: True)(n)]

    def accept_friend_request(self, user_id, verbose=False) -> bool | dict:
        """
        Accepts an incoming friend request from `user_id`. Returns `True` if successful and `False` otherwise.
        
        If `verbose=True`, returns the full response from the server.
        """
        url = "https://us-central1-retro-media.cloudfunctions.net/acceptFriend"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        r = requests.post(url, headers=headers, json={"data": {"uid": user_id}})
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return r.json() if verbose else True

    def reject_friend_request(self, user_id, verbose=False) -> bool | dict:
        """
        Rejects an incoming friend request from `user_id`. Returns `True` if successful and `False` otherwise.
        
        If `verbose=True`, returns the full response from the server.
        """
        url = "https://us-central1-retro-media.cloudfunctions.net/rejectFriendRequest"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        r = requests.post(url, headers=headers, json={"data": {"uid": user_id}})
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return r.json() if verbose else True

    def post_comment(self, owner_id, media_id, week_id, text) -> str:
        """Posts a comment on a media item. Returns the new comment ID."""
        media_id = media_id.rsplit(".", 1)[0] if "." in media_id else media_id
        uid = self.get_current_user_id()
        db = self._get_firestore_client()

        if not week_id or not text.strip():
            raise ValueError("A week ID and nonempty comment are required.")
        probe = db.collection("users").document(owner_id).collection("media").document(week_id).collection("items").document(media_id).get()
        if not probe.exists:
            raise ValueError("Target post was not found. No comment was written.")
        target = probe.to_dict()
        media_url = target.get("fullSizeURL")
        media_created_at = target.get("createdAt")
        if not media_url:
            raise ValueError("Target post has no photo URL. No comment was written.")

        comment_id = str(uuid.uuid4()).upper()
        doc = {
            "uid": uid,
            "text": text,
            "targetMediaId": media_id,
            "targetMediaCreatorId": owner_id,
            "createdAt": time.time(),
        }
        if week_id:
            doc["targetMediaWeekId"] = week_id
        if media_url:
            doc["targetMediaURL"] = media_url
        if media_created_at:
            doc["targetMediaCreatedAt"] = media_created_at
        comment_ref = db.collection("users").document(owner_id).collection("receivedComments").document(comment_id)
        comment_ref.set(doc)
        saved = comment_ref.get()
        saved_data = saved.to_dict() if saved.exists else {}
        if any(saved_data.get(key) != doc[key] for key in
               ("uid", "text", "targetMediaId", "targetMediaWeekId")):
            raise RuntimeError("Comment write returned, but read-back could not confirm it. Check Retro before retrying.")
        return comment_id

    def delete_media(self, week_id, media_id) -> None:
        """Deletes a media item from `users/{uid}/media/{week_id}/items/{media_id}`."""
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        db.collection("users").document(uid).collection("media").document(week_id).collection("items").document(media_id).delete()

    def give_key(self, user_id) -> None:
        """Gives a key to `user_id`."""
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        db.collection("users").document(uid).collection("friends").document(user_id).update({"hasGivenKey": True})

    def revoke_key(self, user_id) -> None:
        """Revokes a key from `user_id`."""
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        db.collection("users").document(uid).collection("friends").document(user_id).update({"hasGivenKey": False})

    def get_liked_media_ids(self, owner_id, week_id) -> set[str]:
        """Return media IDs you have liked for one owner's week."""
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        query = db.collection("users").document(owner_id).collection("receivedLikes").where(filter=FieldFilter("uid", "==", uid))
        return {data["targetMediaId"] for doc in query.stream()
                if (data := doc.to_dict()).get("targetMediaWeekId") == week_id
                and isinstance(data.get("targetMediaId"), str)}

    def like_media(self, owner_id, media_id, week_id) -> None:
        """Likes a media item."""
        media_id = media_id.rsplit(".", 1)[0] if "." in media_id else media_id
        uid = self.get_current_user_id()
        db = self._get_firestore_client()

        try:
            probe = db.collection("users").document(owner_id).collection("media").document(week_id).collection("items").document(media_id).get()
        except PermissionDenied:
            raise RuntimeError("Retro denied reading the target post. No like was written.") from None
        if not probe.exists:
            raise ValueError("Target post was not found. No like was written.")
        media_url = probe.to_dict().get("fullSizeURL")

        doc = {
            "uid": uid,
            "targetMediaId": media_id,
            "targetMediaWeekId": week_id,
            "targetMediaCreatorId": owner_id,
            "createdAt": time.time(),
        }
        if media_url:
            doc["targetMediaURL"] = media_url
        like_ref = db.collection("users").document(owner_id).collection("receivedLikes").document(f"{media_id}_{uid}")
        expected = ("uid", "targetMediaId", "targetMediaWeekId", "targetMediaCreatorId")
        try:
            # An absent like may not be readable under the service's rules.
            # Create only: never overwrite an existing like or reset its timestamp.
            like_ref.create(doc)
        except AlreadyExists:
            pass
        except PermissionDenied:
            raise RuntimeError("Retro rejected creating the like (PermissionDenied). No new like was saved.") from None
        try:
            saved = like_ref.get()
        except PermissionDenied:
            raise RuntimeError("The like was created or already exists, but Retro denied verification. Check the app before retrying.") from None
        if not saved.exists or any(saved.to_dict().get(key) != doc[key] for key in expected):
            raise RuntimeError("Like write returned, but read-back could not confirm it.")

    def unlike_media(self, owner_id, media_id) -> None:
        """Removes a like from a media item."""
        media_id = media_id.rsplit(".", 1)[0] if "." in media_id else media_id
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        try:
            db.collection("users").document(owner_id).collection("receivedLikes").document(f"{media_id}_{uid}").delete()
        except PermissionDenied:
            raise RuntimeError("Retro rejected removing the like (PermissionDenied).") from None

    def get_album(self, album_id) -> dict | None:
        """
        Gets album metadata from Firestore. Returns `None` if the album does not exist.

        Return format:
        ```
        {
            "id": str,
            "name": str,
            "creatorId": str,
            "createdAt": datetime,
            "updatedAt": datetime,
            "publicSlug": str,                       # short share slug (e.g. "aeozZ0Q"); same as journalSlug on media items
            "coverFont": str,                        # e.g. "roslindale"
            "mediaSortOrder": str,                   # e.g. "newest_first"
            "editPermission": str,                   # e.g. "creator_only", "all_members"
            "sharingPermission": str,                # e.g. "all_members"
            "manageMembershipPermission": str,       # e.g. "all_members"
            "canJoinFromPublicSlug": bool,
            "profilePhotoURL": str | None,
        }
        ```
        """
        db = self._get_firestore_client()
        doc = db.collection("journals").document(album_id).get()
        if not doc.exists:
            return None
        return {"id": doc.id, **doc.to_dict()}

    def get_album_media(self, album_id) -> list[dict]:
        """
        Gets all media items in a journal/album, ordered oldest-first.

        Items have the same fields as `get_week_media`. Key fields:
        ```
        [
            {
                "id": str,
                "creatorId": str,
                "createdAt": float,                  # unix timestamp (seconds), when photo was taken
                "uploadedAt": float,                 # unix timestamp (seconds)
                "uploadedInCurrentWeek": bool,
                "fullSizeURL": str,                  # Firebase Storage download URL (.webp thumbnail)
                "thumbHash": str,
                "imageWidth": float,
                "imageHeight": float,
                "isKeyholdersOnly": bool,
                "videoDurationSeconds": float,       # 0.0 for photos
                "videoURL": str,                     # optional (video only), Mux HLS stream URL
                "originalVideoURL": str,             # optional (video only), Firebase Storage URL of original .mov
                "isMuxVideo": bool,                  # optional (video only)
                "muxAssetID": str,                   # optional (video only)
                "timeZoneOffset": float,             # optional
                "locationName": str,                 # optional
                "localAssetIdentifier": str,         # optional, iOS PHAsset identifier
                "captionCommentId": str,             # optional
                "taggedUsers": list[str],            # optional
            },
            ...
        ]
        ```
        """
        db = self._get_firestore_client()
        ref = db.collection("journals").document(album_id).collection("media").order_by("createdAt")
        results = []
        try:
            for doc in ref.stream():
                results.append({"id": doc.id, **doc.to_dict()})
        except PermissionDenied:
            print("PermissionDenied: journals media subcollection")
        return results

    def add_album_member(self, album_id, user_ids) -> bool | dict:
        """Adds a member to an album. Returns `True` if successful and `False` otherwise."""
        url = "https://us-central1-retro-media.cloudfunctions.net/addJournalMembers"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        r = requests.post(url, headers=headers, json={"data": {"uids": user_ids, "journalId": album_id}})
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True
    
    def remove_album_member(self, album_id, user_id) -> bool | dict:
        """Removes a member from an album. Returns `True` if successful and `False` otherwise."""
        url = "https://us-central1-retro-media.cloudfunctions.net/removeFromJournal"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        r = requests.post(url, headers=headers, json={"data": {"uid": user_id, "journalId": album_id}})
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True
    
    def make_album_admin(self, album_id, user_id) -> bool | dict:
        """Promotes a member to admin in an album. Returns `True` if successful and `False` otherwise."""
        url = "https://us-central1-retro-media.cloudfunctions.net/makeJournalAdmin"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        r = requests.post(url, headers=headers, json={"data": {"uid": user_id, "journalId": album_id}})
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True

    def get_user_profile_picture(self, user_id) -> Image.Image | None:
        """Gets a user's profile picture as a PIL Image. Returns `None` if the user has no profile picture."""
        db = self._get_firestore_client()
        doc = db.collection("users").document(user_id).get()
        if not doc.exists:
            return None
        url = doc.to_dict().get("profilePhotoURL")
        if not url:
            return None
        r = requests.get(url, headers=self.get_auth_header())
        r.raise_for_status()
        return Image.open(io.BytesIO(r.content))

    def get_media_comments(self, owner_id, media_id) -> list[dict]:
        """
        Gets comments for a media item. Returns a list of comments, where each comment is a dict with the following keys:
        ```
        [
            {
                "id": str,                       # comment ID
                "uid": str,                      # user ID of the commenter
                "text": str,                     # comment text
                "createdAt": int,                # unix ms timestamp
                "targetMediaId": str,
                "targetMediaURL": str,           # Firebase Storage URL
                "targetMediaCreatorId": str,
                "targetMediaCreatedAt": float,
                "targetMediaWeekId": str,        # e.g. "2026_23"
            },
            ...
        ]
        ```
        """
        db = self._get_firestore_client()
        comments_ref = db.collection("users").document(owner_id).collection("receivedComments")
        docs = comments_ref.where(filter=FieldFilter("targetMediaId", "==", media_id)).stream()
        results = []
        for doc in docs:
            data = doc.to_dict()
            results.append({"id": doc.id, **data})
        return results

    def _get_firestore_client(self) -> firestore.Client:
        """Returns a Firestore client authenticated with the current auth token."""
        creds = Credentials(token=self.get_auth_token())
        return firestore.Client(project="retro-media", credentials=creds)

    def get_week_media(self, user_id, week_id) -> list[dict]:
        """Gets media items for a given user and week. Returns a list of media items, where each item is a dict with the following keys:
        ```
        [
            {
                "id": str,                                 # Firestore document ID (same as cloudId)
                "cloudId": str,                            # Firebase Storage filename; not on memory posts
                "fullSizeURL": str,                        # Firebase Storage download URL
                "creatorId": str,                          # user ID of the uploader
                "imageHeight": float,                      # not on memory posts
                "imageWidth": float,                       # not on memory posts
                "thumbHash": str,                          # ThumbHash encoded as base64
                "blurHash": str,                           # BlurHash encoded string
                "uploadedAt": float,                       # unix timestamp (seconds)
                "createdAt": float,                        # unix timestamp (seconds), when taken
                "isKeyholdersOnly": bool,
                "uploadedInCurrentWeek": bool,
                "localAssetIdentifier": str,               # iOS PHAsset identifier (e.g. "UUID/L0/001"); Firestore journal doc ID on journal posts
                "videoDurationSeconds": float,             # 0.0 for photos
                "timeZoneOffset": float,                   # optional, UTC offset in seconds (e.g. -14400 = EDT)
                "locationName": str,                       # optional
                "captionCommentId": str,                   # optional
                "taggedUsers": list[str],                  # optional, list of tagged user IDs
                "deepDeletionEdges": list[str],            # optional, Firestore paths to clean up on delete
                "repostedMediaOriginalPath": str,          # optional, exists on reposts
                "repostedMediaOriginalOwner": str,         # optional, exists on reposts
                "memoryType": str,                         # optional, exists on memory posts (e.g. "onThisWeek")
                "memoryCreatedAt": float,                  # optional, exists on memory posts
                "journalSlug": str,                        # optional, present when posted to a journal; matches `publicSlug` on the journal doc
                "videoURL": str,                           # optional (video only), Mux HLS stream URL
                "originalVideoURL": str,                   # optional (video only), Firebase Storage URL of original .mov
                "isMuxVideo": bool,                        # optional (video only), True once Mux has processed the video
                "muxAssetID": str,                         # optional (video only), Mux asset ID
            },
            ...
        ]
        ```
        """
        db = self._get_firestore_client()
        items_ref = db.collection("users").document(user_id).collection("media").document(week_id).collection("items")
        results = []
        for doc in items_ref.stream():
            data = doc.to_dict()
            results.append({"id": doc.id, **data})

        return results

    def get_threads(self, member_filter: dict = None, include_deleted=False) -> list[dict]:
        """
        Returns the current user's DM threads.

        #### Arguments:
            `member_filter`: `{"member_ids": [str], "exclusive": bool}` to filter threads by members. If `"exclusive"` is `True`, only returns threads that include all and only the specified member IDs. Otherwise, returns threads that include all specified member IDs and possibly others.
            `include_deleted`: if `False` (default), excludes threads where `lastDeletedAt` is set.

        #### Returns:
        ```
        [
            {
                "id": str,                          # thread ID
                "pushNotificationsEnabled": bool,
                "joinedAt": datetime,
                "lastDeletedAt": datetime,          # optional, present if user deleted the thread
            },
            ...
        ]
        ```
        """
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        results = []
        for doc in db.collection("users").document(uid).collection("messageThreads").stream():
            data = {"id": doc.id, **doc.to_dict()}
            if not include_deleted and data.get("lastDeletedAt"):
                continue
            if member_filter:
                thread_members = set(self.get_thread_members(doc.id))
                required = set(member_filter["member_ids"])
                if member_filter.get("exclusive"):
                    if thread_members != required | {uid}:
                        continue
                else:
                    if not required.issubset(thread_members):
                        continue
            results.append(data)
        return results

    def get_thread_members(self, thread_id) -> list[str]:
        """Returns the member user IDs for a thread."""
        # for 1 on 1 threads, reads from `canonicalThreadId` on the top-level doc
        # for group threads, reads from the `messageThreads/{thread_id}/members` subcollection
        
        db = self._get_firestore_client()
        top = db.collection("messageThreads").document(thread_id).get()
        if not top.exists:
            return []
        canonical = top.to_dict().get("canonicalThreadId")
        if canonical:
            return canonical.split("_")
        return [doc.id for doc in db.collection("messageThreads").document(thread_id).collection("members").stream()]

    def get_messages(self, thread_id, limit=50) -> list[dict]:
        """Returns messages from the specified thread, ordered oldest-first.

        Common fields on all message types:
        ```
        {
            "id": str,
            "type": str,                   # see types below
            "senderId": str,
            "createdAt": datetime,
            "clientCreatedAt": float,      # unix seconds timestamp
            "journalId": null,             # optional - haven't found a case where it isn't null
            "profileUserId": null,         # optional - haven't found a case where it isn't null

        }
        ```

        Type-specific fields:

        `type="text"`:
        ```
        {
            "text": str,
            "clientMessageId": str,
            "replyToMessageId": str,       # optional
            "link": {                      # optional, present when text is a URL the app resolved
                "url": str,
                "title": str,
                "description": str,
                "imageURL": str,
            },
        }
        ```

        `type="photo"`:
        ```
        {
            "photoURL": str,               # storage path: messageThreads/media/{threadId}/{senderId}/{messageId}.webp
            "photoWidthPx": int,
            "photoHeightPx": int,
            "photoThumbHash": str,
            "clientCreatedAt": float,
        }
        ```

        `type="users_added"`:
        ```
        {
            "users": list[str],            # list of user IDs that were added
            "clientMessageId": None,
            "text": None,
            "replyToMessageId": None,
        }
        ```

        `type="post"` (shared post):
        ```
        {
            "postOwnerId": str,
            "postMediaId": str,
            "postWeekId": str,
            "postJournalId": str | None,
            "text": str | None,            # caption sent with the shared post
            "clientMessageId": None,
            "replyToMessageId": None,
        }
        ```
        """
        
        db = self._get_firestore_client()
        ref = db.collection("messageThreads").document(thread_id).collection("messages").order_by("createdAt").limit(limit)
        return [{"id": doc.id, **doc.to_dict()} for doc in ref.stream()]

    def send_message(self, thread_id, text) -> str:
        """Sends a text DM to an existing thread. Returns the new message ID."""
        uid = self.get_current_user_id()
        db = self._get_firestore_client()
        msg_ref = db.collection("messageThreads").document(thread_id).collection("messages").document()
        msg_ref.set({
            "clientMessageId": str(uuid.uuid4()).upper(),
            "senderId": uid,
            "type": "text",
            "text": text,
            "createdAt": firestore.SERVER_TIMESTAMP,
            "clientCreatedAt": float(time.time() * 1000),
        })
        return msg_ref.id

    def create_message_thread(self, user_ids) -> str | bool:
        """Creates a message thread (DM group/individual chat). Returns the message thread ID if successful, `False` otherwise."""
        url = "https://us-central1-retro-media.cloudfunctions.net/createMessageThread"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"members": user_ids}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return r.json()["result"]["messageThreadId"]
    
    def add_message_thread_members(self, user_ids, message_thread_id) -> bool:
        """Adds members to an existing message thread. Returns `True` if successful, `False` otherwise."""
        url = "https://us-central1-retro-media.cloudfunctions.net/addMessageThreadMembers"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {"uids": user_ids, "messageThreadId": message_thread_id}}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True

    def upload_media(self, image: Image.Image, image_time: float = None, image_location: str = None, album_id: str = None) -> dict:
        """
        Uploads a photo and creates the Firestore media document. Returns the new media item dict.

        `image` must be a PIL Image. `image_time` is the timestamp when the image was taken (defaults to now).
        The image is converted to .webp before upload. Pass `album_id` to associate the post with an album.
        """
        uid = self.get_current_user_id()

        image_time = time.time() if image_time is None else image_time
        image_time_datetime = datetime.fromtimestamp(image_time)
        iso = image_time_datetime.isocalendar()
        week_id = f"{iso[0]}_{iso[1]:02d}"

        media_id = str(uuid.uuid4()).upper()
        storage_path = f"media/{uid}/{week_id}/{media_id}.webp"
        encoded_path = urllib.parse.quote(storage_path, safe="")

        buf = io.BytesIO()
        image.save(buf, format="WEBP")
        image_bytes = buf.getvalue()

        upload_url = f"https://firebasestorage.googleapis.com/v0/b/retro-media-multi/o?uploadType=media&name={encoded_path}"
        r = requests.post(upload_url, headers={**self.get_auth_header(), "Content-Type": "image/webp"}, data=image_bytes)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error uploading to Storage: {r.text}")
            raise
        download_token = r.json().get("downloadTokens", "")
        full_size_url = f"https://firebasestorage.googleapis.com/v0/b/retro-media-multi/o/{encoded_path}?alt=media&token={download_token}"

        now_ts = time.time()
        doc = {
            "cloudId": media_id,
            "fullSizeURL": full_size_url,
            "creatorId": uid,
            "imageWidth": float(image.width),
            "imageHeight": float(image.height),
            "thumbHash": "",
            "uploadedAt": now_ts,
            "createdAt": image_time,
            "isKeyholdersOnly": False,
            "uploadedInCurrentWeek": datetime.now().isocalendar()[:2] == iso[:2],
            "localAssetIdentifier": "",
            "videoDurationSeconds": 0.0,
        }
        if album_id:
            doc["journalSlug"] = self.get_album(album_id)["publicSlug"]
            doc["localAssetIdentifier"] = album_id
        if image_location:
            doc["locationName"] = image_location

        db = self._get_firestore_client()
        post_ref = db.collection("users").document(uid).collection("media").document(week_id).collection("items").document(media_id)
        post_ref.create(doc)
        saved = post_ref.get()
        if not saved.exists or any(saved.to_dict().get(key) != doc[key] for key in
                                   ("creatorId", "cloudId", "fullSizeURL", "createdAt")):
            raise RuntimeError("Image uploaded, but post read-back could not confirm it. Check Retro before retrying.")

        return {"id": media_id, **doc}

    def tag_user(self, media_id, week_id, user_id) -> bool:
        """Tags a user in one of your own media items. Returns `True` if successful and `False` otherwise."""
        uid = self.get_current_user_id()
        url = "https://us-central1-retro-media.cloudfunctions.net/tagMediaForUser"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {
            "postMediaId": media_id,
            "postWeekId": week_id,
            "postOwnerId": uid,
            "postIsKeyholdersOnly": False,
            "userId": user_id,
        }}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True

    def untag_user(self, media_id, week_id, user_id) -> bool:
        """Removes a tag from one of your own media items. Returns `True` if successful and `False` otherwise."""
        uid = self.get_current_user_id()
        url = "https://us-central1-retro-media.cloudfunctions.net/removeMediaTagForUser"
        headers = {"content-type": "application/json", "Authorization": f"Bearer {self.get_auth_token()}"}
        payload = {"data": {
            "postMediaId": media_id,
            "postWeekId": week_id,
            "postOwnerId": uid,
            "postIsKeyholdersOnly": False,
            "userId": user_id,
        }}
        r = requests.post(url, headers=headers, json=payload)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print(f"Error: {r.text}")
            return False
        return True
