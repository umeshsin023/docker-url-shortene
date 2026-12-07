# Docker URL Shortener

A URL shortener packaged as a **Docker** image, run locally with **Docker Compose**, deployed to **Kubernetes**, and published automatically to **GitHub Container Registry** by a **GitHub Actions** pipeline.

**Tech:** Docker (multi-stage build), Docker Compose, Kubernetes (Deployments, Services, probes, ConfigMap, Kustomize), GitHub Actions, GitHub Container Registry, Redis, Python (Flask, gunicorn)

## Architecture

```
 git push
    |
    v
 GitHub Actions:  unit tests -> compose smoke test -> build image -> push to ghcr.io
                                                                          |
                                                                          v
 Kubernetes cluster (namespace: url-shortener)                  ghcr.io/umeshsingh023/
                                                                 docker-url-shortener
   Service "url-shortener" (port 80)                                      |
          |                                                               |
   +------+-------+      pulls image  <------------------------------------+
   | Pod   | Pod  |   Deployment: 2 replicas, rolling updates,
   | Flask | Flask|   readiness + liveness probes, resource limits
   +------+-------+
          |
   Service "redis" (port 6379) -> Pod: Redis
```

## What this project shows

- **Multi-stage Dockerfile:** dependencies are built in one stage, and only the finished environment is copied into a slim runtime image. Dependency layers are cached, so rebuilds are fast.
- **Container best practices:** runs as a non-root user, has a `HEALTHCHECK`, logs to stdout, uses a `.dockerignore`.
- **Docker Compose:** the app waits for Redis to be healthy before starting, and Redis data lives in a named volume.
- **Kubernetes:** 2 replicas with zero-downtime rolling updates, readiness and liveness probes that check different things, CPU and memory requests and limits, configuration in a ConfigMap, and a restricted security context.
- **CI/CD:** every push runs tests, starts the whole stack with Compose and checks it works, and only then publishes the image. Pull requests run the checks without publishing.

## API

| Method | Path | Description |
|--------|------|-------------|
| POST | `/shorten` | Body: `{"url": "https://example.com/long/path"}`. Returns a short code and short URL |
| GET | `/<code>` | Redirects (HTTP 302) to the original URL and counts the click |
| GET | `/stats/<code>` | Returns the original URL, click count and creation time |
| GET | `/health` | Liveness check (process is up) |
| GET | `/ready` | Readiness check (can reach Redis) |

Only absolute `http` and `https` URLs are accepted.

## Run with Docker Compose

Needs [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```powershell
docker compose up --build
```

Open http://localhost:8080 in a browser. In a second terminal, create a short link:

```powershell
# Windows PowerShell
Invoke-RestMethod -Method Post -Uri http://localhost:8080/shorten -ContentType "application/json" -Body '{"url":"https://github.com"}'
```

```bash
# macOS / Linux / WSL
curl -X POST http://localhost:8080/shorten -H "Content-Type: application/json" -d '{"url":"https://github.com"}'
```

Copy the `short_url` from the response and open it in your browser. It redirects to the original site. Then look at the click count:

```powershell
Invoke-RestMethod -Uri http://localhost:8080/stats/<code>
```

Stop everything with `Ctrl+C`, or remove it fully (including stored data):

```powershell
docker compose down -v
```

## Run the tests (no Docker needed)

```powershell
python -m venv .venv
.venv\Scripts\activate            # macOS / Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cd app
pytest -v
```

The tests run against both the in-memory store and a fake Redis.

## Deploy to Kubernetes

You need a cluster and `kubectl`. The easiest local option is **Docker Desktop**: Settings, Kubernetes, Enable Kubernetes. [kind](https://kind.sigs.k8s.io/) and minikube also work.

### Option A: pull the image from GitHub Container Registry

1. Push this project to GitHub (see below) and wait for the **publish** job in the Actions tab to finish.
2. Make the image public so the cluster can pull it without a login: on GitHub open your profile, **Packages**, `docker-url-shortener`, **Package settings**, **Change visibility**, **Public**.
3. Deploy:

```powershell
kubectl apply -k k8s
kubectl -n url-shortener rollout status deployment/url-shortener
kubectl -n url-shortener port-forward svc/url-shortener 8080:80
```

Open http://localhost:8080 (leave the port-forward running).

### Option B: build the image locally (no registry needed)

```powershell
docker build -t ghcr.io/umeshsingh023/docker-url-shortener:latest ./app
kind load docker-image ghcr.io/umeshsingh023/docker-url-shortener:latest   # kind only
kubectl apply -k k8s
```

With Docker Desktop's built-in Kubernetes (kubeadm mode) skip the `kind load` line, because the cluster shares your local images.

### Things to try (great for learning and for interviews)

```powershell
kubectl -n url-shortener get pods                                   # see the 2 app pods and Redis
kubectl -n url-shortener scale deployment/url-shortener --replicas=4
kubectl -n url-shortener delete pod <one-of-the-app-pods>           # Kubernetes recreates it
kubectl -n url-shortener logs deployment/url-shortener
kubectl -n url-shortener describe deployment url-shortener
kubectl apply -f k8s/extras/hpa.yaml                                # optional autoscaling (needs metrics-server)
```

Remove everything:

```powershell
kubectl delete -k k8s
```

## CI/CD pipeline

`.github/workflows/ci.yml` runs on every push to `main` and on pull requests:

1. **Unit tests and manifests:** `pytest`, then render the Kubernetes manifests with Kustomize.
2. **Compose smoke test:** builds the image, starts the app with Redis, then checks `/health`, `/ready`, creating a link, the 302 redirect, and the stats.
3. **Publish** (only on pushes to `main`): logs in to `ghcr.io` with the built-in `GITHUB_TOKEN` and pushes the image tagged `latest` and with the commit SHA. No secrets to set up.

## Troubleshooting

- **`ImagePullBackOff` in Kubernetes:** the cluster cannot get the image. Either make the GitHub package public (Option A step 2) or build and load it locally (Option B).
- **Port 8080 already in use:** change the left side of `8080:8000` in `docker-compose.yml`, or the port in the `port-forward` command.
- **`docker compose` not found:** update Docker Desktop. Older installs use `docker-compose` with a hyphen.
- **Pods stay `0/1 Ready`:** run `kubectl -n url-shortener describe pod <name>`. The app is only ready when it can reach Redis.
- **Publish job fails with a permissions error:** in the repo go to Settings, Actions, General, Workflow permissions, and allow read and write.

## Notes and limits

- Redis runs without persistence in Kubernetes to keep the demo simple, so links are lost if the Redis pod restarts. Compose does keep data in a volume. For durable data in Kubernetes use a StatefulSet with a PersistentVolumeClaim.
- There is no authentication or rate limiting, so do not expose it publicly as is.

## Ideas to extend it

- Deploy the same image to AWS ECS Fargate or Google Cloud Run
- Package the manifests as a Helm chart
- Add an Ingress with a domain name and HTTPS
- Scan the image for vulnerabilities with Trivy in the pipeline
- Deploy automatically with Argo CD or GitHub Actions

## Resume bullets

- Containerized a Flask and Redis application with a multi-stage, non-root Docker image and orchestrated it locally with Docker Compose, including health checks and persistent storage.
- Deployed to Kubernetes using Deployments, Services, ConfigMaps, readiness and liveness probes, resource limits and zero-downtime rolling updates, managed with Kustomize.
- Built a GitHub Actions CI/CD pipeline that runs unit tests, smoke-tests the full container stack, and publishes versioned images to GitHub Container Registry on every merge.
