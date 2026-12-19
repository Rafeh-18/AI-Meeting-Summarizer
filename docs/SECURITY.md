# Clario security and deployment notes

## Required production configuration

Set these variables in Render (or the production backend environment), never in
the repository:

- `FLASK_ENV=production`
- `DATABASE_URL`
- `GROQ_API_KEY`
- `SECRET_KEY` (at least 32 random characters)
- `JWT_SECRET_KEY` (at least 32 random characters)
- `FRONTEND_ORIGINS` (one or more comma-separated HTTPS origins; never `*`)
- `UPLOAD_FOLDER` and `PDF_FOLDER` pointing to durable storage

Production JWT cookies are `Secure`, `HttpOnly`, and `SameSite=None` to support
the Vercel frontend and Render backend on different sites. The frontend must
send the CSRF token from the JWT CSRF cookie in `X-CSRF-TOKEN` for state-changing
requests. Do not expose either JWT cookie to JavaScript.

## File storage

Uploaded files and generated reports are stored below user-specific directories
with server-generated filenames. A production deployment must use a durable,
access-controlled volume or object storage adapter; ephemeral application disks
will lose files on redeploy.

Audio uploads are first written to a unique temporary file in the target user
directory. Size, container signature, and duration validation complete before
the complete file is atomically published with a same-filesystem, no-overwrite
hard-link operation. Unreadable or zero-length audio is rejected, and temporary
or newly published files are removed when validation or meeting persistence
fails. Cleanup is confined to the configured upload root; cleanup failures are
logged for operational follow-up. If the process crashes after publication but
before the database commit, the published file can remain as an orphan because
filesystem and database commits are not one transaction; orphan reconciliation
is a separate operational step.

Meeting deletion writes a durable cleanup ledger record in the same database
transaction as chat-message and meeting-row deletion. Files are removed only
after that transaction commits. Missing files are treated as already cleaned;
failed audio/PDF cleanup keeps the ledger row in `pending` status. Operators can
retry records with `flask retry-deletion-cleanups`. Cleanup rows are locked while
being processed, so concurrent retry workers do not process the same record at
the same time. A crash after file deletion but before the cleanup status commit
is safe to retry because deleted files are treated as missing. The ledger does
not make PostgreSQL and filesystem operations one atomic transaction, and the
command is intentionally manual rather than running at application startup.

PDF reports are generated in a same-directory temporary file, validated, and
atomically replaced into the final report path. If the database update for
`has_pdf` fails after replacement, the valid PDF is intentionally retained and
`has_pdf` may remain false until a later reconciliation or regeneration. This
avoids deleting a valid report because metadata persistence failed.

## Secret rotation

No API key is committed in this repository. Audit Git history and deployment
settings before launch. Rotate any OpenAI/Groq credential that was ever exposed,
and do not include secrets in logs, issue reports, screenshots, or client bundles.

## Manual verification before launch

1. Confirm the exact Vercel origin is listed in `FRONTEND_ORIGINS`.
2. Set frontend `VITE_API_URL` to the backend URL including `/api`.
3. Verify HTTPS cookies and CSRF behavior in a production-like browser session.
4. Upload valid and malformed files at the configured size boundary.
5. Confirm a user cannot retrieve another user's meeting or report.
6. Confirm durable storage backups and retention policies.
