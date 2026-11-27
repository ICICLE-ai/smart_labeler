# k8s — deploying the triage service on NRP

[triage-service.yaml](triage-service.yaml) is a template for NRP (Nautilus). It holds four
objects:

| Object | Notes |
|---|---|
| `PersistentVolumeClaim` `protorcd-triage-data` | 50 Gi, `ReadWriteOnce`, mounted at `/data`: datasets, session journals, image cache |
| `Deployment` `protorcd-triage` | **1 replica, `Recreate` strategy.** Sessions live in the process, and the volume is RWO, so two pods must never run at once. Requests 2 CPU and 8 Gi, with limits of 4 CPU and 10 Gi. Health checks on `/healthz` |
| `Service` `protorcd-triage` | Port 80 → container port 8000 |
| `Ingress` `protorcd-triage` | Public hostname for the browser's WebSocket |

## Steps

1. Build and push the image from the parent folder:
   `docker build -t <REGISTRY>/protorcd-triage:<TAG> .` and `docker push …`.
2. Replace every `<PLACEHOLDER>` in the YAML:
   - the image;
   - the storage class and ingress class;
   - the hostname;
   - `S3_ENDPOINT_URL`;
   - `TRIAGE_CORS_ORIGINS` (Smart Labeler's origin).
3. Create the secret once. Never commit its values:
   ```bash
   kubectl -n <NAMESPACE> create secret generic protorcd-triage \
     --from-literal=TRIAGE_API_TOKEN=<token> \
     --from-literal=AWS_ACCESS_KEY_ID=<key> --from-literal=AWS_SECRET_ACCESS_KEY=<secret>
   ```
4. Apply the template: `kubectl -n <NAMESPACE> apply -f triage-service.yaml`
5. Point Smart Labeler at the service:
   - `TRIAGE_SERVICE_URL`: the address the backend uses;
   - `TRIAGE_PUBLIC_URL`: the address the browser uses;
   - `TRIAGE_API_TOKEN`: the same token as the secret.

## Sizing

A loaded dataset takes about 0.8 GB per 100k proposals (DINOv3 1280 + BioCLIP 768 floats
per proposal). The memory limit must cover `TRIAGE_POOL_CACHE_SIZE` loaded datasets (2 by
default).

## WebSockets

A reviewer's socket can sit idle between batches. Uvicorn pings every 20 s. If the
ingress controller closes idle connections sooner than that, raise its timeout with the
annotations in the Ingress.
