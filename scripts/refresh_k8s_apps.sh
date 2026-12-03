#!/bin/sh
# Update app images and apply additive service migrations; never reseed/delete DBs.
set -eu
case "$(kubectl config current-context)" in
  minikube) ;;
  *) echo 'Use the prepared Minikube context.' >&2; exit 1 ;;
esac
docker compose -f compose.microservices.yaml build web academic identity billing documents
for app in academic identity billing documents web; do
  minikube image load "tutordesk-${app}:demo"
  kubectl -n tutordesk-demo rollout restart "deployment/${app}"
  kubectl -n tutordesk-demo rollout status "deployment/${app}" --timeout=180s
done
kubectl -n tutordesk-demo exec deployment/web -- python scripts/smoke_microservices.py --read-only
echo 'App update complete. Existing database volumes and records were preserved.'
