# TutorDesk demo day

Prepared Codespace: congenial-trout-v649576vx74w3x67.
Kubernetes profile: minikube. Namespace: tutordesk-demo.

## Resume the prepared environment

Open the Codespace terminal at /workspaces/TutorDesk:

~~~bash
minikube start --driver=docker --cpus=2 --memory=4096
kubectl -n tutordesk-demo rollout restart deployment/academic deployment/billing deployment/documents deployment/identity deployment/web
for service in academic billing documents identity web; do kubectl -n tutordesk-demo rollout status deployment/$service --timeout=180s; done
kubectl -n tutordesk-demo get deployments,statefulsets,pvc
kubectl -n tutordesk-demo exec deployment/web -- python scripts/smoke_microservices.py --read-only
kubectl -n tutordesk-demo port-forward service/web 5000:5000
~~~

Keep the final command running. Open **Ports → 5000 → Open in Browser**, keeping
visibility **Private**. If another terminal already has that port-forward
running, use it instead of starting a second copy.

Resuming this prepared cluster does not require rebuilding images, reinstalling
dependencies or seeding again. PVCs retain the records. Do not delete the
Codespace, cluster, namespace or volumes. A different/new Codespace needs the
full setup from [MICROSERVICES_DEMO.md](MICROSERVICES_DEMO.md).

## Accounts

Staff use /login and families use /family/login. Read the private
TUTORDESK_DEMO_PASSWORD value from .env before screen sharing. Do not display
database/JWT secrets or commit that file.

| Center | Manager | Family |
|---|---|---|
| Jounieh | jounieh.staff1@demo.tutordesk.test | jounieh.family1@demo.tutordesk.test |
| Beirut | beirut.staff1@demo.tutordesk.test | beirut.family1@demo.tutordesk.test |

For restricted staff access, replace staff1 with staff2 (attendance) or staff3
(billing). The password is the same fictional-demo password.

## Suggested demonstration sequence

1. Sign in as a manager. Show classes, families, attendance and billing. Explain
   that the website calls the appropriate independent HTTP services.
2. Show a saved notice draft/history entry. Documents owns the saved log; the
   website composes its wording using Academic/Billing data.
3. Sign out and use a family account to show its own children/classes. Use the
   other center's account to demonstrate isolation. The account determines the
   center and permissions, not a browser role selector.
4. Show Kubernetes Deployments, Services and Pods:

   ~~~bash
   kubectl -n tutordesk-demo get deployments,services,pods
   kubectl -n tutordesk-demo get statefulsets,pvc
   ~~~

5. Identify the four service Deployments plus the website. Identify five
   database workloads and Bound PVCs. Explain that the extra website database
   is the retained legacy bootstrap source during incremental extraction.
6. Demonstrate pod replacement if time permits:

   ~~~bash
   kubectl -n tutordesk-demo rollout restart deployment/academic deployment/identity
   kubectl -n tutordesk-demo rollout status deployment/academic --timeout=180s
   kubectl -n tutordesk-demo rollout status deployment/identity --timeout=180s
   kubectl -n tutordesk-demo exec deployment/web -- python scripts/smoke_microservices.py --read-only
   ~~~

   This one-replica demo can briefly return unavailable during replacement.
   Successful checks afterwards confirm persisted accounts and records remain.
7. Show GitHub Actions and image publishing. Distinguish passing tests, built
   images and running deployments.

## Exact specification scenario (TD-33)

The opt-in scenario script creates fictional classes/family records and runs
all six specification steps through real service APIs. Billing is checked
historically on **11 October 2026**; the compatible makeup lesson is upcoming.
The expected result is availability 0, USD 30 overdue of USD 70 outstanding,
and a saved French reminder draft. No message is delivered or money transferred.

~~~bash
kubectl -n tutordesk-demo exec deployment/web -- python scripts/spec_scenario.py --allow-demo-scenario
~~~

For Compose, use docker compose -f compose.microservices.yaml exec -T web
followed by the same Python command. The integration workflow runs this on
both Docker Compose and Kubernetes.

## Verified baseline

PR [#32](https://github.com/Lea0375/TutorDesk/pull/32) merged as
fb54cac378529c46720bb31cfe73c90d5750c722.

- [Four-service integration on merged main](https://github.com/Lea0375/TutorDesk/actions/runs/46990743527): Docker and kind Kubernetes acceptance checks, last-seat concurrency and pod-replacement persistence.
- [Published service images](https://github.com/Lea0375/TutorDesk/actions/runs/46990743575): all five commit-tagged images published after retrying a registry failure.
- In the prepared Codespace, all five application Deployments reached 1/1,
  five database PVCs were Bound, and Minikube HTTP checks passed again after
  replacing Academic and Identity pods.

## Hosting and scope

The Render site can remain in Billing + Documents mode with IDENTITY_URL and
ACADEMIC_URL unset. That is separate from the four-service Kubernetes demo.
Full Render extraction still needs workspace access, service configuration and
a reviewed data migration. The paused UI redesign is not included.
