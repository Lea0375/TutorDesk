# Connect Identity and Academic to the existing Render website

Deploying the APIs is separate from routing the website to them. Keep the
website's IDENTITY_URL and ACADEMIC_URL unset until the copy below is verified.
Do not run seed_reference.py, seed_microservices.py or setup_microservices.py
against the live database. This procedure preserves IDs and password hashes;
users keep their own passwords. Billing and Documents data remain in place.

## Deploy the APIs first

Use the latest main commit, Docker runtime, the same region as PostgreSQL, and
health check `/health/ready`. The Dockerfile in each root already migrates its
own schema and starts Gunicorn. Redeploy older instances before importing.

| Setting | Academic | Identity |
|---|---|---|
| Root directory | services/academic | services/identity |
| Dockerfile | ./Dockerfile | ./Dockerfile |
| DATABASE_URL | Existing database internal URL | Same database internal URL |
| Schema variable | ACADEMIC_DB_SCHEMA=academic | IDENTITY_DB_SCHEMA=identity |
| TUTORDESK_JWT_SECRET | Existing website service secret | Same secret |
| ACADEMIC_URL | Unset | Academic service URL |

A shared PostgreSQL server is supported, with separate schemas. It remains a
shared failure/resource boundary. This does not provide physically independent
databases like the prepared Kubernetes setup does. The free APIs can sleep.

## Prepare in a private Codespace terminal

The person who can access the Render database performs this step. Never paste a
connection string or secret into chat, GitHub, a screenshot or a command argument.
Update the checkout to latest main first; retain any local work before pulling.
Install `requirements-dev.txt` into the project's Python environment if needed.

Read the database's **external** URL into an environment variable without echo:

```bash
read -rsp 'Render external database URL: ' DATABASE_URL; echo
export DATABASE_URL
umask 077
mkdir -p .private-backups
```

Back up using a PostgreSQL client matching the server major version or newer.
This example is for PostgreSQL 16; change the image if Render runs a newer major.
The environment variable is forwarded without its value appearing in shell history.

```bash
docker run --rm -e DATABASE_URL postgres:16 sh -c 'exec pg_dump "$DATABASE_URL" --format=custom --no-owner --no-privileges' > .private-backups/pre-service-import.dump
```

Check the command succeeded and the dump is nonempty. Keep it private and retain
it after cutover. A backup header check cannot substitute for a tested restore.

Migrations for the source and destination must already be deployed. Do not use
the website's plain `public` schema as either service's destination. The import
will refuse conflicting destination records, unexpected target-only records,
accounts attached to archived families, or a repeat import after data changed.

```bash
python scripts/import_service_data.py
```

This is a dry run: only table counts are printed, never password hashes or rows.
If it fails, stop and investigate; do not drop schemas or overwrite records.

## Freeze, copy and switch

1. Ask everyone to stop using the website. Set `TUTORDESK_MAINTENANCE=1` on the
   website and wait until that deployment is fully live and old instances stop.
   Confirm `/login` returns maintenance (503). Health checks remain available.
   Pause any independent jobs/API clients that write these source/destination
   tables too. Do not redeploy or let testers use either API during the copy.
2. Run a fresh backup while frozen (repeat the backup command above), then apply:

   ```bash
   python scripts/import_service_data.py --apply --writes-paused --backup-confirmed --backup-file .private-backups/pre-service-import.dump
   python scripts/import_service_data.py
   ```

   All copied tables must have equal source/target counts and zero missing,
   target-only or conflicting records. This is a single transaction; failure
   rolls back the copy. It never updates/deletes source records. Metadata includes
   owner center grants, private setup links and existing sessions. Destination
   triggers run in the destination schema. Billing/Documents tables are untouched.
3. While maintenance stays enabled, set the WEBSITE's `ACADEMIC_URL` and
   `IDENTITY_URL` to the new services. Keep its existing DATABASE_URL, Billing,
   Documents and cookie/JWT secrets. Deploy and check all API readiness endpoints.
4. Remove `TUTORDESK_MAINTENANCE` (or set it to 0), deploy, then test an existing
   manager login, allowed center switching, restricted staff login, family login,
   classes, enrollment, attendance, Billing and Notices. Try one new disposable
   class and verify it appears through Academic. Do not delete real history.
5. Keep the old public tables and private backup. They are no longer authoritative
   for extracted accounts/academic records. Do not run this copy again as a sync.
   Do not rerun the bootstrap scripts as an import substitute.

If anything fails **before new business writes begin**, keep maintenance enabled
and remove the two website URLs to return to the unchanged source tables.
**After writes begin on the new services**, simply removing the URLs would expose
stale source data. Freeze again and reconcile/restore deliberately instead.

## Presentation fallback

If there is not enough time to finish and verify this procedure, leave the
website in Billing + Documents mode. Show the already-tested full four-service
Kubernetes deployment in the prepared Codespace. Be explicit about which runtime
uses which services. Render services running idle are deployed, but not integrated.
