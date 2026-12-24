# Post Studio API

From this directory:

```sh
python -m pip install -r requirements.txt
python serve.py --host 127.0.0.1 --port 8080
```

`GET /api/auth/status` reports whether the initial account has been created. The process serves
`/api/` by default. For local development, run `npm run dev` in `apps/web`, which starts the API
with `--static-dir public` using the built frontend.

## Configuration

| Setting | Purpose |
| --- | --- |
| `POST_STUDIO_DB` | SQLite path. Defaults to `apps/api/data/post-studio.db` on new installs. |
| `POST_STUDIO_SECRET_KEY` | URL-safe base64 of 32 random bytes. Local installs can use the generated `apps/api/data/secret.key`. |
| `POST_STUDIO_ALLOWED_ORIGINS` | Comma-separated exact HTTPS frontend origins, e.g. `https://example.cloudfront.net`. Leave unset for same-host development. |

Copy `.env.example` to `.env` for local overrides. Process environment variables take precedence.
For existing installations, the API also reads `apps/web/.env` as a fallback. An existing
`apps/web/data/post-studio.db` is used if the new default DB does not exist; existing local key
files remain usable. On EC2, keep the absolute database path and key already configured in
`/etc/post-studio.env`.

Passwords are hashed with scrypt, session tokens are hashed in SQLite, and bot tokens are encrypted
with AES-256-GCM. Chats, templates, and history are scoped by account and bot but not encrypted at
rest. Back up the database and the encryption key separately. Attachments are forwarded in memory.

See [AWS deployment](../../deploy/aws/README.md) for the EC2 service and CloudFront routing.
