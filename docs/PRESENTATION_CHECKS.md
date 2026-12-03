# Final website and Kubernetes checks

## Render website

The website currently uses Billing and Documents. Identity and Academic are
deployed separately; keep their website URLs unset until the existing-data copy
is performed after the presentation. Readiness confirms a service/database is
reachable, not that it contains imported accounts or is connected to the website.

Owner: Staff lists each person's sign-in name. Create accounts with private
one-use setup links; the recipient chooses their own password. Families work the
same way from a family profile's Manage family access link. No email provider is
required to share a link directly, and no saved passwords are displayed.

| Account | Allowed operations |
|---|---|
| Owner/Manager | Create/edit classes; add families and children before enrollment; enroll; attendance and makeups; Billing/Notices; manage staff and parent access; archive/restore and delete unused records |
| Attendance staff | View classes/families; enroll; edit family contact information; record attendance; book makeups; permitted notices |
| Billing staff | View classes/families; manage tuition plans/payments, statements and financial notices |
| Parent | View their own active children and confirmed classes; manage their own password; no staff/owner tools |

Center switching requires an explicit owner grant. Other accounts remain bound
to their own center. Permanent deletion is only for unused records; linked
attendance, enrollment, payment, account or notice history must be retained.

Check: owner switching; one disposable family/child/class creation and edit;
archive/restore; safe unused deletion; parent sign-in; restricted staff denial;
class search and Next/Previous; Billing; saved Notices. Do not use a real payment
or delete real history to test. Free Render services may need time to wake up.

## Prepared Codespace Kubernetes

This runs separately from Render and uses independent service databases with
fictional records. Open the existing Codespace `congenial-trout-v649576vx74w3x67`.
In its terminal, from `/workspaces/TutorDesk`:

```bash
minikube status
kubectl -n tutordesk-demo get deployments,services,pods
kubectl -n tutordesk-demo get statefulsets,pvc
kubectl -n tutordesk-demo exec deployment/web -- python scripts/smoke_microservices.py --read-only
```

If stopped, first run `minikube start --driver=docker --cpus=2 --memory=4096`.
If the checkout and running images predate the latest website changes, update the
checkout normally, then run `sh scripts/refresh_k8s_apps.sh`. This rebuilds only
applications, applies additive migrations and preserves database volumes. Allow
several minutes. Do not delete the namespace, PVCs, cluster or Codespace; do not
rerun the seeding scripts to refresh the interface.

To open this website, keep this terminal command running:

```bash
kubectl -n tutordesk-demo port-forward service/web 5000:5000
```

Open Ports > 5000 > Open in Browser; keep port visibility Private. Use the
Codespace account instructions in `docs/DEMO_DAY.md`, not Render credentials.
Read the private password before screen sharing; never show `.env` or Kubernetes
Secrets on screen.

### Show replacement of one application pod

In another terminal:

```bash
kubectl -n tutordesk-demo get pods -l app=billing
kubectl -n tutordesk-demo delete pod -l app=billing
kubectl -n tutordesk-demo rollout status deployment/billing --timeout=180s
kubectl -n tutordesk-demo get pods -l app=billing
kubectl -n tutordesk-demo exec deployment/web -- python scripts/smoke_microservices.py --read-only
```

The new application pod has a different name. Its database/PVC remain intact.
Do not delete `billing-db` or storage. One replica means a short Billing outage
during replacement; this is recovery, not uninterrupted high availability.

Say: "The website calls four independent HTTP services: Identity, Academic,
Billing and Documents. Each has its own application Deployment and database in
this cluster. Kubernetes maintains the desired pod count and replaces a deleted
application pod. Persistent volumes keep database records across pod replacement."

Show five application Deployments (four services plus web) and five database
StatefulSets/PVCs (four service databases plus the retained website/bootstrap DB).
Separate databases improve isolation, but dependent workflows can still fail:
Identity affects authenticated access, Academic affects academic/family workflows,
and Billing/Documents affect their own functions and any dependent composites.
Render's shared PostgreSQL remains a shared failure boundary; Kubernetes in a
single-node Codespace also has a shared host/cluster failure boundary.
