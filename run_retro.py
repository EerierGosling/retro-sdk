"""Browse Retro photos and optionally comment. Run with ./examples/terminal/run_retro.sh."""

import argparse
import base64
import contextlib
import io
import json
import os
import re
import sys
import tempfile
from getpass import getpass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

import requests

from retro_sdk import Retro

SESSION_PATH = Path(__file__).resolve().parent / ".retro-session.json"


def save_session(retro, path=SESSION_PATH):
    """Persist only the refresh credential, using an atomic owner-only file."""
    if not isinstance(retro.refresh_token, str) or not retro.refresh_token:
        raise RuntimeError("Login returned no refresh token; session was not saved.")
    descriptor, temporary = tempfile.mkstemp(prefix=".retro-session-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump({"refresh_token": retro.refresh_token}, stream)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def restore_session(retro, path=SESSION_PATH):
    if not path.exists():
        return False
    try:
        token = json.loads(path.read_text()).get("refresh_token")
        if not isinstance(token, str) or not token:
            raise ValueError("Missing refresh token")
    except (ValueError, AttributeError):
        raise RuntimeError("Saved session is invalid. Use --fresh-login with a recent verification HAR.") from None
    retro.refresh_token = token
    # The SDK may print response bodies on errors; keep them out of terminal logs.
    with contextlib.redirect_stdout(io.StringIO()):
        retro._refresh_auth_token()
    return True


@contextlib.contextmanager
def request_diagnostics():
    """Report failing endpoints without exposing request data or credentials."""
    original = requests.sessions.Session.request

    def request(session, method, url, **kwargs):
        kwargs.setdefault("timeout", 30)
        response = original(session, method, url, **kwargs)
        if response.status_code >= 400:
            endpoint = urlsplit(url)
            detail = ""
            try:
                error = response.json().get("error", {})
                if isinstance(error, dict):
                    status = error.get("status") or error.get("message")
                    if isinstance(status, str) and re.fullmatch(r"[A-Z][A-Z0-9_ -]{0,79}", status):
                        detail = f" ({status})"
            except (ValueError, AttributeError):
                pass
            raise RuntimeError(
                f"{method.upper()} {endpoint.hostname}{endpoint.path}: "
                f"HTTP {response.status_code}{detail}"
            )
        return response

    with patch.object(requests.sessions.Session, "request", request):
        yield


def login_from_har(retro, path):
    """Exchange a successful official-app verification token, without replaying SMS."""
    capture = json.loads(Path(path).expanduser().read_text())
    for entry in reversed(capture.get("log", {}).get("entries", [])):
        endpoint = urlsplit(entry.get("request", {}).get("url", ""))
        response = entry.get("response", {})
        if (endpoint.hostname != "us-central1-retro-media.cloudfunctions.net"
                or endpoint.path != "/verifyCodeV2" or response.get("status") != 200):
            continue
        content = response.get("content", {})
        body = content.get("text", "")
        if content.get("encoding") == "base64":
            body = base64.b64decode(body).decode("utf-8")
        token = json.loads(body).get("result", {}).get("token")
        if isinstance(token, str) and token:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    retro.get_refresh_token(token)
            except RuntimeError as exc:
                if "INVALID_CUSTOM_TOKEN" in str(exc) or "TOKEN_EXPIRED" in str(exc):
                    raise RuntimeError(
                        "The captured login token was rejected. Capture a fresh successful "
                        "verifyCodeV2 response, then run with --fresh-login --login-har PATH."
                    ) from None
                raise
            return
    raise RuntimeError("This HAR has no successful verifyCodeV2 response containing a login token.")


def login_by_sms(retro):
    phone = input("Your Retro phone number (include country code, e.g. +1...): ").strip()
    if not phone.startswith("+") or not phone[1:].isdigit():
        raise ValueError("Enter your phone number in international format, starting with +.")

    print("Sending a verification SMS...")
    # The SDK prints authentication responses, including tokens. Keep those private.
    with contextlib.redirect_stdout(io.StringIO()):
        retro.send_code(phone)
    code = getpass("SMS verification code (hidden): ").strip()
    with contextlib.redirect_stdout(io.StringIO()):
        authenticated = retro.verify_code(code, phone_number=phone)
    if not authenticated:
        raise RuntimeError("Login failed. Check the SMS code and try again.")


def choose_user(retro):
    print("\nLoading your friends...")
    relationships = retro.get_friend_statuses()
    friends = []
    unavailable_profiles = 0
    for relationship in relationships:
        if relationship.get("status") != "accepted":
            continue
        user_id = relationship["id"]
        try:
            profile = retro.get_user(user_id) or {}
        except Exception:
            profile = {}
            unavailable_profiles += 1
        username = profile.get("username", "")
        name = profile.get("fullName", "")
        label = f"{name} (@{username})" if name and username else name or (f"@{username}" if username else user_id)
        friends.append({"id": user_id, "label": label,
                        "has_key": bool(relationship.get("hasReceivedKey"))})
    friends.sort(key=lambda friend: friend["label"].casefold())
    print(f"\nFriends ({len(friends)}):")
    for number, friend in enumerate(friends, 1):
        key_label = " [you have their key]" if friend["has_key"] else ""
        print(f"  {number}. {friend['label']}{key_label}")
    if unavailable_profiles:
        print(f"Could not load {unavailable_profiles} profile names; showing their IDs instead.")
    if not friends:
        print("No accepted friends returned. You can still enter a username below.")
    while True:
        selection = input("\nChoose a friend number, type @username, or Enter for your account: ").strip()
        if not selection:
            return retro.get_current_user_id()
        if selection.isdigit():
            number = int(selection)
            if 1 <= number <= len(friends):
                return friends[number - 1]["id"]
            print("Choose one of the listed numbers, or prefix a numeric username with @.")
            continue
        user_id = retro.get_user_id(selection.lstrip("@"))
        if user_id:
            return user_id
        print("No exact username match. Try again.")


def comment_on_post(retro, owner_id, week_id, item, number):
    text = input("Comment text (Enter to cancel): ").strip()
    if not text:
        print("Comment canceled.")
        return
    print(f"\nPost {number} in week {week_id}")
    print(f"Comment: {text}")
    if input("Type SEND to publish this comment: ").strip() != "SEND":
        print("Comment canceled. Nothing was sent.")
        return
    try:
        comment_id = retro.post_comment(owner_id, item["id"], week_id, text)
    except Exception as exc:
        raise RuntimeError(
            f"Comment submission could not be confirmed ({type(exc).__name__}). "
            "Check the post in Retro before trying again."
        ) from None
    print(f"Comment verified in the database. Comment ID: {comment_id}")
    print("This confirms storage; visibility and notifications in Retro are not verified.")


def like_status(item, liked_ids):
    if liked_ids is None:
        return "Like status unavailable"
    media_id = item.get("id", "").rsplit(".", 1)[0]
    return "Liked by you" if media_id in liked_ids else "Not liked by you"


def post_actions(retro, owner_id, week_id, media, liked_ids=None):
    if not media:
        return
    while True:
        selection = input("\nSelect a post number, or Enter to finish: ").strip()
        if not selection:
            return
        if not selection.isdigit() or not 1 <= int(selection) <= len(media):
            print("Choose one of the displayed post numbers.")
            continue
        number = int(selection)
        item = media[number - 1]
        if not item.get("id"):
            print("This post has no media ID; cannot interact with it.")
            continue
        while True:
            print(f"\nPost {number}: {like_status(item, liked_ids)}")
            action = input("[l]ike, [u]nlike, [c]omment, or Enter to choose another post: ").strip().lower()
            if not action:
                break
            if action in ("c", "comment"):
                comment_on_post(retro, owner_id, week_id, item, number)
                continue
            if action not in ("l", "like", "u", "unlike"):
                print("Choose l, u, or c, or press Enter to go back.")
                continue
            unlike = action in ("u", "unlike")
            verb = "unlike" if unlike else "like"
            try:
                if unlike:
                    retro.unlike_media(owner_id, item["id"])
                else:
                    retro.like_media(owner_id, item["id"], week_id)
            except RuntimeError:
                raise
            except Exception as exc:
                raise RuntimeError(
                    f"{verb.capitalize()} could not be confirmed ({type(exc).__name__}). Check Retro before retrying."
                ) from None
            if liked_ids is not None:
                media_id = item["id"].rsplit(".", 1)[0]
                if unlike:
                    liked_ids.discard(media_id)
                else:
                    liked_ids.add(media_id)
            if unlike:
                print(f"Retro acknowledged removing your like from post {number}.")
            else:
                print(f"Like verified in the database for post {number}. App visibility is not verified.")


def publish_photo(retro):
    print("Photo posting is temporarily disabled after an uploaded post caused app crashes.")
    print("The upload format needs validation against the official app before posting again.")
    return


def main():
    parser = argparse.ArgumentParser(description="Log in to Retro and inspect available photo weeks.")
    parser.add_argument("--login-har", metavar="PATH", help="Use a recent official-app verifyCodeV2 HAR instead of requesting SMS")
    parser.add_argument("--fresh-login", action="store_true", help="Ignore the saved session and sign in again")
    args = parser.parse_args()
    retro = Retro()
    if not args.fresh_login and restore_session(retro):
        print("Logged in using your saved session.")
    elif args.login_har:
        print("Exchanging the login token from your local capture...")
        login_from_har(retro, args.login_har)
    else:
        login_by_sms(retro)
    save_session(retro)
    print("Session saved locally in .retro-session.json (owner-only access). Keep this file private.")

    while True:
        action = input("\n[b]rowse friends, [p]ost a photo, or [q]uit (Enter to browse): ").strip().lower()
        if action in ("p", "post"):
            publish_photo(retro)
            continue
        if action in ("q", "quit"):
            return
        if action in ("", "b", "browse"):
            break
        print("Choose b, p, or q.")

    user_id = choose_user(retro)
    if not user_id:
        raise RuntimeError("No user found.")

    profile = retro.profile_weeks_v2(user_id)
    weeks = profile.get("weeks", [])
    print("\nAvailable weeks:")
    print(json.dumps(weeks, indent=2, default=str))
    if not weeks:
        print("Retro's profileWeeksV2 endpoint returned no weeks for this profile.")
        print("Photos can still be available through the media endpoint even when this list is empty.")
        year, week_number, _ = datetime.now().isocalendar()
        current_week = f"{year}_{week_number:02d}"
        week = input(f"\nEnter a known week ID, Enter for {current_week}, or q to quit: ").strip()
        if week.lower() == "q":
            return
        week = week or current_week
    else:
        week = input("\nEnter a week ID to inspect (or Enter to quit): ").strip()
        if not week:
            return
    if not re.fullmatch(r"\d{4}_(0[1-9]|[1-4]\d|5[0-3])", week):
        raise ValueError("Use a week ID such as 2026_49.")
    media = retro.get_week_media(user_id, week)
    try:
        liked_ids = retro.get_liked_media_ids(user_id, week)
    except Exception as exc:
        liked_ids = None
        print(f"Could not read like status ({type(exc).__name__}); status will show as unavailable.")
    print(f"\nFound {len(media)} media items:")
    for number, item in enumerate(media, 1):
        print(f"\nPost {number}: {like_status(item, liked_ids)}")
        print(json.dumps({key: item[key] for key in
                          ("id", "createdAt", "fullSizeURL", "videoURL")
                          if key in item}, indent=2, default=str))
    post_actions(retro, user_id, week, media, liked_ids)


if __name__ == "__main__":
    try:
        with request_diagnostics():
            main()
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
        sys.exit(130)
    except Exception as exc:
        # Avoid printing HTTP bodies or URLs that might contain credentials.
        if isinstance(exc, (ValueError, RuntimeError)):
            print(f"Error: {exc}", file=sys.stderr)
        else:
            print(f"Request failed ({type(exc).__name__}). The unofficial API may have changed, "
                  "or your account may not have access.", file=sys.stderr)
        sys.exit(1)
