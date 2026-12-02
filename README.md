# TutorDesk

TutorDesk supports tutoring-center classes, enrollment, attendance, makeup
lessons, family contacts, tuition plans and recorded payments. Families have
a separate sign-in and can view their own children and classes. Access is
limited by the account's center and role.

Built for EECE 430 with Python 3.12, Flask, PostgreSQL 16, Docker, GitHub Actions
and Kubernetes.

## Architecture

The browser uses the website. The website calls four independent HTTP services.
Each business service owns its database.

| Component | Responsibility | Source |
|---|---|---|
| Website | Pages, translations, CSRF and browser cookies | tutordesk_app/ |
| Identity | Credentials, accounts, roles and revocable sessions | services/identity/ |
| Academic | Families, students, classes, sessions, enrollment, attendance and makeups | services/academic/ |
| Billing | Tuition plans, installments, payments, allocations and balances | services/billing/ |
| Documents | Saved notice drafts, recipients and sent history | services/documents/ |

Academic keeps booking/capacity rules in its own transactions. Services exchange
reference IDs through APIs; they do not join another service's tables. Center
settings in Academic and family display names in Identity are local projections.

Extraction is incremental: the website database remains a legacy bootstrap
source, and the website still composes statements and notice wording.
See [service boundaries and limitations](docs/MICROSERVICES_DEMO.md#deployment-boundaries).

## Start the fictional demo in Codespaces

Open this repository on main in GitHub Codespaces. Docker runs remotely, so
Docker Desktop is not required on the laptop. From the repository root:

~~~bash
python scripts/setup_microservices.py
docker compose -f compose.microservices.yaml up -d --build --wait --wait-timeout 240
docker compose -f compose.microservices.yaml --profile setup run --rm seed
docker compose -f compose.microservices.yaml exec -T web python scripts/smoke_microservices.py --read-only
~~~

Open **port 5000** from the Codespaces Ports panel and keep it **Private**.
Staff use /login; families use /family/login.

| Center | Manager | Family |
|---|---|---|
| Jounieh Learning Center | jounieh.staff1@demo.tutordesk.test | jounieh.family1@demo.tutordesk.test |
| Beirut Study House | beirut.staff1@demo.tutordesk.test | beirut.family1@demo.tutordesk.test |

The password is the private TUTORDESK_DEMO_PASSWORD setting in the generated
.env file. Never commit that file or display its secrets during screen sharing.
No email provider is required: owners provision password-based accounts.
Accounts ending in staff2 have attendance access; staff3 have billing access.

The dedicated stack has separate persisted databases for the four services and
the website bootstrap source. Seeding is opt-in, accepts only the fictional
reference centers and preserves existing records and credentials. It is not
a migration for production data.

Stop with docker compose -f compose.microservices.yaml stop. Resume with
docker compose -f compose.microservices.yaml up -d --wait. Do not remove the
named volumes when you want to retain data.

## Kubernetes

For initial Minikube setup and image loading, follow
[MICROSERVICES_DEMO.md](docs/MICROSERVICES_DEMO.md#kubernetes-with-minikube).
For the already prepared presentation Codespace, use
[DEMO_DAY.md](docs/DEMO_DAY.md).

The website and four services run as Deployments. PostgreSQL databases run as
StatefulSets with persistent volume claims. The deployment script accepts only
Minikube/kind contexts and creates the isolated tutordesk-demo namespace.

## Existing hosted deployment

IDENTITY_URL and ACADEMIC_URL are opt-in. When unset, the website keeps using
its existing authentication and academic tables. Existing database, secrets,
BILLING_URL and DOCUMENTS_URL settings remain in use. Once a new service URL is
configured, its flows use that service and return unavailable on failure rather
than silently reading legacy tables.

Full Render extraction requires workspace access, service configuration and a
reviewed migration. Running the fictional demo does not migrate or replace the
hosted database.

## Validation and images

~~~bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
node --test tests/test_save_recovery.js
~~~

Database tests require dedicated test databases; local runs without those
settings report skips. Use GitHub Actions for actual database/container evidence.
Run independent service tests from each service directory with python -m pytest -q.

The **Four-service integration** workflow builds all five images, verifies both
centers' manager/family journeys, isolation, retry safety and last-seat
concurrency, then checks persistence after Docker and Kubernetes replacement.
The **Publish service images** workflow publishes all five commit-tagged images
to GHCR from main. Existing website, Billing and Documents workflows remain.

## Documentation

- [Demo-day startup and presentation sequence](docs/DEMO_DAY.md)
- [Service setup, ownership and limitations](docs/MICROSERVICES_DEMO.md)
- [Sprint access controls and reference data](docs/SPRINT_2_3_DELIVERY.md)

Earlier task folders are retained as historical submissions. Run the current
application and service stack from the repository root.
