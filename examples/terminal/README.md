# Retro terminal app example

[Back to the SDK README](../../README.md)

The terminal app browses friends and photo links, shows your liked status, and lets you comment, like, and unlike posts.

## Run the terminal app

Requires Python **3.10 or newer** and an internet connection.

From this repository's directory:

```bash
./examples/terminal/run_retro.sh
```

The launcher creates `.venv` if needed. If importing the SDK fails, it installs the editable package plus Pillow, google-auth, and google-cloud-firestore into that environment.

For manual setup:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e . Pillow google-auth google-cloud-firestore
```

## Login using your account capture

Use Proxyman on your iPhone to capture your login. Sign in to Retro with your phone number and enter the SMS code.

### Set up Proxyman on iPhone

1. Open Proxyman and follow its setup screen to install and start its local VPN configuration.
2. Generate its certificate and follow the Safari download prompt.
3. On the iPhone, open **Settings → General → VPN & Device Management**, select the downloaded Proxyman profile, and install it.
4. Enable that certificate under **Settings → General → About → Certificate Trust Settings**.
5. Return to Proxyman. Reopen **How to Setup** if its readiness check has not updated.

See the [official Proxyman iOS walkthrough](https://proxyman.com/posts/2021-10-17-Getting-Started-With-Proxyman-For-iOS) for setup and sharing details.

### Capture and export the successful login

1. Start recording in Proxyman before signing in to Retro.
2. Find `us-central1-retro-media.cloudfunctions.net`. Press and hold a request, then select **Enable SSL Proxying** from the menu.
3. In the official Retro app, complete phone-number login and enter the SMS code.
4. In Proxyman, find **`POST /verifyCodeV2`** with status **200**.
5. Export the request and response as a **HAR file**.
6. AirDrop the HAR to your Mac, then stop recording in Proxyman.

### Import the HAR into the terminal app

```bash
./examples/terminal/run_retro.sh --fresh-login --login-har "/absolute/path/to/verification.har"
```

After the successful exchange, normal launches use the saved refresh session:

```bash
./examples/terminal/run_retro.sh
```

To use that capture by default, put its absolute path on a single line in `.retro-login-har` in this repository. The launcher reads that file when invoked **without arguments**.

```text
/absolute/path/to/verification.har
```

After login, the script saves the refresh token in `.retro-session.json` with owner-only file permissions. This file is plaintext and grants account access. Subsequent runs refresh the saved session instead of exchanging the original HAR token again. Saved sessions can still expire or be revoked.

If there is no saved session and the captured token is rejected, obtain a fresh successful verification capture. To replace an existing session or switch accounts, run:

```bash
./examples/terminal/run_retro.sh --fresh-login --login-har "/absolute/path/to/fresh-verification.har"
```

Delete `.retro-session.json` to remove the saved local credential. If the capture path has changed, also update `.retro-login-har` for future logins.

HAR files can contain phone numbers, SMS codes, authentication tokens, and private media links. Keep them outside version control and redact credentials before sharing diagnostics.

To try SMS login, run `python run_retro.py --fresh-login` inside the activated environment without `--login-har`. This bypasses the launcher's default path file and the saved session, but there has been some issues with this.

## Browse and interact

1. After login, press Enter or `b` to browse. `q` quits. The `p` option currently reports that uploads are disabled.
2. Select a numbered friend, type an exact username (optionally prefixed with `@`), or press Enter for your own account. Prefix numeric usernames with `@` to distinguish them from list selections.
3. Choose a week such as `2026_49`. If the week list is empty, press Enter to try the current ISO week, enter a known week ID, or enter `q` to quit. The default week uses the computer's local date.
4. Review the numbered posts, their liked status, and photo URLs. Select a post number first, then choose an action for that post. Numbers describe the current query result and can change between runs; the printed post ID is the stable identifier.

At the post action menu:

| Input | Action |
| --- | --- |
| `l` or `like` | Create your like on the selected post, or verify an existing like. |
| `u` or `unlike` | Remove your like from the selected post. |
| `c` or `comment` | Enter text for the selected post, review it, and type `SEND` to publish. |
| Enter | Return to post selection. Press Enter again there to finish. |
