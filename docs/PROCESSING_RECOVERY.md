# Processing recovery operations

Clario processes meetings synchronously in the Flask request process. The
recovery timeout is intentionally conservative because supported recordings
can be up to six hours and the current transcription pipeline does not expose
a safe heartbeat callback during every long-running provider request.

## Configuration

| Variable | Default | Valid values | Meaning |
| --- | ---: | --- | --- |
| `PROCESSING_STALE_TIMEOUT_SECONDS` | `43200` (12 hours) | Positive integer | Age after which a tokenized `processing` attempt may be recovered. |
| `MAX_PROCESSING_ATTEMPTS` | `3` | Positive integer | Maximum number of processing claims, including retries. |

These settings are read at application startup. Non-numeric, zero, and negative
values fail application configuration validation. The 12-hour default is
deliberately longer than the six-hour recording limit; it reduces the risk of
recovering a legitimate long-running worker. It also means a genuinely
abandoned job can remain marked `processing` for up to the configured timeout.

## Recovery command

Run the explicit maintenance command from the backend environment after the
database has been migrated:

```powershell
cd backend
flask --app run:app recover-stale-meetings
```

The command reports examined, recovered, and retry-exhausted meetings. It does
not run during Flask startup, expose an HTTP endpoint, or delete files.

## Legacy processing rows without tokens

Rows created by an older deployment may have `status = 'processing'` and a
NULL `processing_token`. They are intentionally excluded from automatic
recovery because there is no token with which to fence an old worker.

Operators should first identify them without modifying data:

```sql
SELECT id, user_id, processing_started_at, processing_attempts,
       last_processing_error
FROM meetings
WHERE status = 'processing'
  AND processing_token IS NULL;
```

After confirming that no old application worker is still processing the row,
take a database backup and manually review the associated meeting/audio. Only
then should an authorized operator move the row to `failed`, clear
`processing_started_at`, and record a safe error through the normal change
management process. Do not assign an arbitrary token or run an automatic bulk
update.
