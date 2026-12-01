# k8s — deploying the triage service on NRP or AWS

One service, two places to run it. Both use the same image and the same base manifests;
each target adds its own volume and its own way in from outside the cluster.

| Path | What |
|---|---|
| [base/](base/) | `Deployment` (1 replica, `Recreate`, uid 1000, probes on `/healthz`) and the in-cluster `Service` `protorcd-triage` |
| [nrp/](nrp/) | 128 Gi Ceph block `PersistentVolumeClaim` and an haproxy `Ingress` on `*.nrp-nautilus.io` |
| [aws/](aws/) | 128 Gi EBS gp3 `PersistentVolumeClaim` and a `LoadBalancer` `Service` (Network Load Balancer) |
| `*/settings.env.example` | Per-target settings. Copy to `settings.env` (git-ignored) |
| [../scripts/build.sh](../scripts/build.sh) | Build for linux/amd64 and push to ghcr.io |
| [../scripts/deploy.sh](../scripts/deploy.sh) | Render the target with its settings and apply it |

**Only one deployment serves at a time.** Live sessions are held in the pod, and each
target has its own volume. A new deployment starts with an empty `/data` unless you copy
it over (see [Moving between NRP and AWS](#moving-between-nrp-and-aws)).

## 1. Build and push the image

From `jobs/protorcd/triage`:

```bash
echo <github token with write:packages> | docker login ghcr.io -u <github user> --password-stdin
scripts/build.sh 1.0.0
```

- Builds for **linux/amd64**, which NRP and EKS nodes need, even on an Apple-silicon Mac.
- Refuses to overwrite a tag that already exists (`--force` overrides). A deploy and its
  rollback must always mean the same image.
- A new ghcr package is private. Make it public in the package settings, or create a pull
  secret in the namespace and set `IMAGE_PULL_SECRET`.
- `scripts/build.sh dev --local` builds for your machine only, to try with `docker run`.

## 2. Fill in the settings

```bash
cp k8s/nrp/settings.env.example k8s/nrp/settings.env   # or k8s/aws/...
```

| Setting | NRP | AWS |
|---|---|---|
| `KUBE_CONTEXT` | Your NRP context. Set it once you have both clusters in kubeconfig | Your EKS context |
| `NAMESPACE` | Your existing NRP namespace | Created if missing |
| `TAG` | The tag from step 1 | Same |
| `STORAGE_CLASS` | `rook-ceph-block` | `gp3` |
| `INGRESS_HOST` | e.g. `protorcd-triage-sailab.nrp-nautilus.io` | — |
| `ACM_CERT_ARN` | — | Optional: adds a TLS listener on 443 |
| `TRIAGE_*`, `S3_*` | Passed to the pod; `TRIAGE_CORS_ORIGINS` must be Smart Labeler's origin | Same |

`TRIAGE_API_TOKEN` never goes in this file. The first deploy creates it as a secret.

## 3. Deploy

```bash
scripts/deploy.sh nrp --dry-run                                  # print what would be applied
TRIAGE_API_TOKEN=$(openssl rand -hex 32) scripts/deploy.sh nrp   # first deploy: creates the secret
scripts/deploy.sh nrp                                            # every later deploy
```

The script shows the context and namespace and asks before applying. It then waits for
the pod and prints the URL and the three settings for Smart Labeler's server:

- `TRIAGE_SERVICE_URL`: how the server reaches the service. On NRP, in the same
  namespace, `http://protorcd-triage`. This path avoids the ingress, so long dataset
  uploads aren't cut off by its timeout.
- `TRIAGE_PUBLIC_URL`: how the browser reaches the service's WebSocket.
- `TRIAGE_API_TOKEN`: the value in the `protorcd-triage` secret.

Changing a `TRIAGE_*` setting and deploying again restarts the pod with the new values.
To change the token: `kubectl -n <ns> delete secret protorcd-triage`, then deploy with a
new `TRIAGE_API_TOKEN`.

## AWS prerequisites

The cluster needs, once:

- The **EBS CSI driver** add-on, for the volume.
- A **gp3 storage class**. EKS ships only gp2, so if `kubectl get storageclass` shows no
  gp3, a cluster admin applies [aws/storageclass-gp3.yaml](aws/storageclass-gp3.yaml).
  It keeps the EBS volume if the claim is deleted.
- The **AWS Load Balancer Controller**, for the Network Load Balancer. Without it the
  `protorcd-triage-lb` Service stays `<pending>`.

**TLS:** the load balancer listens on plain HTTP port 80. Smart Labeler is served over
https, and browsers refuse a `ws://` WebSocket from an https page. So reviewers need one
of:

- `ACM_CERT_ARN` set, and a DNS CNAME from the certificate's hostname to the load
  balancer. `TRIAGE_PUBLIC_URL` is then `https://<that hostname>`.
- CloudFront in front of the load balancer.

An EBS volume lives in one availability zone, and the pod is always scheduled there.

## Moving between NRP and AWS

1. Scale the old deployment to zero: `kubectl -n <ns> scale deployment/protorcd-triage --replicas=0`.
2. Deploy the new target.
3. Optional: copy the data. Journals are small, while datasets can be several GB:
   ```bash
   # with the old pod running (scale it back to 1 briefly), from your machine:
   kubectl --context <old> -n <ns> cp <old-pod>:/data ./triage-data
   kubectl --context <new> -n <ns> cp ./triage-data/. <new-pod>:/data
   kubectl --context <new> -n <ns> rollout restart deployment/protorcd-triage
   ```
4. Point Smart Labeler's `TRIAGE_SERVICE_URL` and `TRIAGE_PUBLIC_URL` at the new address,
   and restart its server.

## Sizing

A loaded dataset takes about 0.8 GB per 100k proposals (DINOv3 1280 + BioCLIP 768 floats
per proposal). The memory limit must cover `TRIAGE_POOL_CACHE_SIZE` loaded datasets (2 by
default). Both claims can grow later (`kubectl edit pvc protorcd-triage-data`), but never
shrink.

## WebSockets

A reviewer's socket can sit idle between batches. Uvicorn pings every 20 s, well inside
NRP haproxy's and the Network Load Balancer's (350 s) idle timeouts.
