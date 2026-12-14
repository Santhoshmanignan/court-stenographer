# Family web pilot

Deploy this branch separately from the desktop launcher. Use fictional cases until confidentiality, provider terms, region, backups and recovery are approved. Anyone with a confirmed email may register and consume shared AI usage. Free services can sleep, pause or change their limits.

## Supabase

1. Create a dedicated Supabase project. Enable email/password signup with email confirmation. Configure custom SMTP for family addresses. The default mail service can restrict delivery to project team members.
2. Default Supabase password reset links work with the Site URL set below. Optionally, with custom SMTP, under Authentication → Email Templates → Reset Password include the code `{{ .Token }}` in the email body. The sign-in page accepts this code and a new password.
3. Copy the project URL, publishable key and PostgreSQL connection URI from Connect. Use the IPv4 session pooler with the database password URL-encoded and SSL enabled (`?sslmode=require`). Keep the URI private. The first start creates a private desk schema and three tables. Use a dedicated database role with schema creation and ownership rights, never expose database credentials to browsers.

## Render

1. Create a Blueprint from this repository and select the branch containing render.yaml. Review pricing before accepting. If using a web service manually, copy the build and start commands from render.yaml and select the free instance if available.
2. Enter the following **server secrets** in Render. Keep them out of Git and chat.

| Name | Value |
| --- | --- |
| SUPABASE_URL | Project URL |
| SUPABASE_PUBLISHABLE_KEY | Supabase publishable key |
| DATABASE_URL | Private PostgreSQL URI |
| DESK_KEY | Generate once with `python -c "import secrets; print(secrets.token_hex(32))"` and store a separate secure recovery copy. Changing or losing it makes existing files unreadable. |
| GEMINI_API_KEY | Shared key restricted to the Gemini API. Configure provider quotas and billing alerts separately. |

3. Set Supabase Authentication → URL Configuration → Site URL to the exact Render HTTPS address. Register two sample accounts, confirm emails, test password recovery, save different documents, sign out and reopen after a redeploy. Verify microphone, AI, downloads and separate workspaces before sharing.

## Operational limits

- Supabase verifies passwords. The app issues its own secure session cookie with a 15-minute idle timeout and 12-hour maximum. Password resets through the app revoke its sessions. For an emergency revocation delete the user's desk.sessions rows as well as disabling Supabase access. An existing live audio connection can last up to 15 minutes.
- PostgreSQL holds encrypted files, including optional clips and personal keys. No public bucket is needed. Owner IDs come from the verified session. Only the server queries this schema. This is server-side encryption. A server operator with the key and database can decrypt the files. Temporary plaintext files exist during processing. Downloads remain on the user's device.
- Each account has 32 MiB of compressed storage including the last 20 register snapshots per type. Maximum request sizes are 8 MiB for audio and 1 MiB for other desk edits. Monitor total database use. Deleted items may remain in previous snapshots. Back up the database separately and test restoring with the same DESK_KEY.
- A shared key allows 60 AI endpoint requests per user and 300 overall per database day, including failures and checks. Each live connection counts once. This does not cap tokens, money or registrations. Personal keys bypass these application quotas. Disabling Gemini still stores work on the server.
- Desktop files are not imported automatically. Do not upload a desktop data directory or .env to the hosting service.

## Test locally

Use Python 3.12 in a virtual environment. Install with `python -m pip install -r requirements-web.txt pytest pgserver` and run `python -m pytest -q`. The web test uses disposable PostgreSQL with simulated Supabase authentication and Gemini. Without pgserver it skips.

## Username accounts

Select Create account and enter a username instead of an email address. Usernames are case-insensitive and use 3–32 ASCII letters, digits or underscores. Passwords must be 12–256 characters. Keep the password in a password manager. These accounts have no email verification or password recovery and are independent of existing email accounts. Username accounts use private PostgreSQL tables and Argon2id password hashes. They do not appear in Supabase Auth's email user list. Open registration allows anyone to use the shared Gemini quota within the app limits.
