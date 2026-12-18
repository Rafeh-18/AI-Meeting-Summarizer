# Clario database migrations

This directory is managed by Flask-Migrate/Alembic.

## Existing PostgreSQL database

The baseline migration describes the tables already created by the application.
It must be **stamped**, not upgraded, on an existing database that already has
the `users`, `meetings`, and `chat_messages` tables:

```powershell
cd backend
flask --app run:app db current
flask --app run:app db stamp 0001_baseline
flask --app run:app db upgrade
```

`stamp` records the revision in `alembic_version`; it does not create, drop, or
alter application tables. Take a PostgreSQL backup and inspect the live schema
before stamping. Do not run `upgrade` against an existing un-stamped database,
because the baseline migration is intended to create tables on new databases.

## New database

```powershell
cd backend
flask --app run:app db upgrade
```

Production startup has `AUTO_CREATE_SCHEMA=false` by default. Apply migrations
as a deployment step before starting the web process. Local development keeps
`AUTO_CREATE_SCHEMA=true` unless explicitly overridden.
