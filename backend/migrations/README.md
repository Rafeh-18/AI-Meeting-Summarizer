# Clario database migrations

This directory is managed by Flask-Migrate/Alembic.

## Existing PostgreSQL database

The baseline migration describes the tables already created by the application.
It must be **stamped**, not replayed, on an existing database that already has
the `users`, `meetings`, and `chat_messages` tables. After stamping the
baseline, `upgrade` applies later migrations, including
`0002_processing_state`:

```powershell
cd backend
flask --app run:app db current
flask --app run:app db stamp 0001_baseline
flask --app run:app db upgrade
```

`stamp` records the revision in `alembic_version`; it does not create, drop, or
alter application tables. Take a PostgreSQL backup and inspect the live schema
before stamping. Do not run `upgrade` against an existing un-stamped database
until you have confirmed that it matches the baseline, because the baseline
migration is intended to create tables on new databases.

Migration `0002_processing_state` only adds nullable/error tracking and retry
counter columns to `meetings`; it does not rewrite or delete meeting data.

## New database

```powershell
cd backend
flask --app run:app db upgrade
```

Production startup has `AUTO_CREATE_SCHEMA=false` by default. Apply migrations
as a deployment step before starting the web process. Local development keeps
`AUTO_CREATE_SCHEMA=true` unless explicitly overridden.
