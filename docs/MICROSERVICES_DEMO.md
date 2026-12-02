# TutorDesk microservices demo

The browser talks to the Flask website. The website calls four separate HTTP
services, each with its own Docker image, process, migrations and database.

| Component | Owns |
|---|---|
| Website | HTML, translations, CSRF and browser cookie handling |
| Identity | Centers, staff, roles, credential hashes, family accounts and revocable sessions |
| Academic | Families, students, classes, occurrences, enrollments, attendance and makeups |
| Billing | Tuition plans, installments, recorded payments, allocations and balances |
| Documents | Saved notice drafts, recipients and sent history |

Academic keeps enrollment/capacity/makeup operations in one local database
transaction. Center settings in Academic and family display names in Identity
are explicit local projections, not cross-service joins. Reference ids cross
service boundaries; foreign keys do not. Identity validates new family-account
provisioning against Academic over HTTP. No email service is needed: owners
provision password-based staff and family accounts.

## Start in Codespaces

Use the `microservices-academic-identity` branch until the PR is merged. Preserve
any uncommitted work before switching branches. The existing Codespace already
has Docker and Compose; a rebuild is not required just to run these commands.

```bash
python scripts/setup_microservices.py
docker compose -f compose.microservices.yaml up -d --build --wait --wait-timeout 240
docker compose -f compose.microservices.yaml --profile setup run --rm seed
docker compose -f compose.microservices.yaml exec -T web python scripts/smoke_microservices.py --read-only
```

Open port **5000** from the Codespaces Ports panel. Keep its visibility private.
Use the password stored locally in `.env` as `TUTORDESK_DEMO_PASSWORD`. The setup
script generates random values and preserves existing settings; none belongs in
GitHub. The project ignores `.env`.

| Center | Manager | Family |
|---|---|---|
| Jounieh Learning Center | `jounieh.staff1@demo.tutordesk.test` | `jounieh.family1@demo.tutordesk.test` |
| Beirut Study House | `beirut.staff1@demo.tutordesk.test` | `beirut.family1@demo.tutordesk.test` |

Use `/login` for staff and `/family/login` for families. Each account's center
and permissions come from its server-resolved session. Staff accounts ending
in `staff2` have attendance access; `staff3` has billing access.

The dedicated stack has five databases. The website database is retained as the
legacy bootstrap/import source and for unchanged readiness checks. After import,
the configured services own the live records for their migrated flows. Do not
keep editing the old tables or rerun a production migration from this demo seed.
Import is opt-in, accepts only the deterministic reference centers, preserves
existing rows and never resets user passwords or recorded payments.

## Stop and resume

```bash
docker compose -f compose.microservices.yaml stop
docker compose -f compose.microservices.yaml up -d --wait
```

Named volumes preserve data. `down` also preserves them. Do not add `-v` when
you want to keep the demo. No service database port is exposed to the browser.

## Kubernetes with Minikube

Use a separate cluster for the demo. Docker Compose already demonstrates the
service split; Kubernetes adds scheduling, health probes, discovery, pod
replacement and persistent storage. Kubernetes does not create the split.

After installing Minikube and kubectl in the Codespace:

```bash
docker compose -f compose.microservices.yaml build
docker compose -f compose.microservices.yaml stop
minikube start --driver=docker --cpus=2 --memory=4096
minikube image load tutordesk-web:demo tutordesk-academic:demo tutordesk-billing:demo tutordesk-documents:demo tutordesk-identity:demo
python scripts/deploy_k8s_demo.py --apply
kubectl -n tutordesk-demo get pods,services,pvc
kubectl -n tutordesk-demo port-forward service/web 5000:5000
```

Keep port-forward running and open Codespaces port 5000. The deployment script
accepts only Minikube or kind contexts and creates only `tutordesk-demo`. It
applies Secrets without printing them, creates five persistent PostgreSQL
StatefulSets, four service Deployments and the website, imports demo data and
runs real HTTP acceptance checks. It uses locally loaded images, with no private
registry credentials required. The CI workflow uses kind for the same manifests.

## What CI verifies

`microservices.yml` tests service clients and API authorization, builds all five
images, runs Compose with independent databases, checks manager and family
sign-in in both centers, loads major pages, races two bookings for one seat,
retries an idempotent class save, provisions a new family through Identity,
checks Documents fee-notice access, and restarts the services. It then loads
the same images into kind, deploys Kubernetes, repeats acceptance checks and
replaces Academic and Identity pods to check persistence.

`service-images.yml` publishes all five images to GHCR from main, tagged by the
exact commit SHA. Existing website and billing workflows remain in place.

## Deployment boundaries

This is a dedicated fictional demo, not an automatic migration of the existing
Render database. Existing Render services need their own reviewed data migration
and service URL/secret configuration in the teammate's workspace. The setup
script does not alter Render or reuse its storage.

The extraction deliberately retains the existing screens. It does not include
the paused UI redesign, email delivery, a public self-registration flow, tutor
assignment across Identity/Academic, or full retirement of legacy website
tables. Generic legacy financial `/api/<resource>` endpoints are not part of
the extracted Academic API; money pages use Billing's purpose-built endpoints.
Statements and notice wording are still composed by the website; Documents
owns the notice log. This matches the incremental extraction approach.

If a configured service fails, the website shows an unavailable response rather
than silently reading its legacy tables. Calls time out after four seconds.
Keep development URLs on the internal network and use TLS for public hosting.
