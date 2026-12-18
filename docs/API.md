# Clario API notes

All endpoints are rooted at `/api` and use HttpOnly cookie JWTs. The frontend
must send the readable CSRF cookie value in `X-CSRF-TOKEN` for `POST`, `PUT`,
`PATCH`, and `DELETE` requests. Authentication failures return JSON with a
non-sensitive `error` message.

## Protected meeting endpoints

- `GET /meetings` — list only the authenticated user's meetings.
- `GET /meetings/<id>` — retrieve an owned meeting.
- `POST /meetings/upload` — multipart upload with `file` and optional `title`.
- `POST /meetings/<id>/process` — process an owned upload.
- `GET /meetings/<id>/pdf` — generate/download an owned report.
- `POST /meetings/<id>/chat` — ask a bounded question about an owned transcript.
- `DELETE /meetings/<id>` — delete the owned meeting and managed files.

Upload validation is performed server-side using configured size and duration
limits, extension/MIME checks, and lightweight container signatures. Stored
filenames are random and never derived from the client filename.

## Configuration

See [`.env.example`](../.env.example) and [`SECURITY.md`](./SECURITY.md).
Production requires explicit HTTPS `FRONTEND_ORIGINS`, database credentials,
AI credentials, and strong application/JWT secrets.
