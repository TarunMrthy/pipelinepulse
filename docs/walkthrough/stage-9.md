# Stage 9 Walkthrough — Dockerfile, CI/CD, and EC2 Deployment

In Stage 9, we containerized the pipeline in [`Dockerfile`](../../Dockerfile), added the one-shot `pipeline` profile service to [`docker-compose.yml`](../../docker-compose.yml), created the GitHub Actions CI/CD workflow ([`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)), and documented `t2.micro` memory limits + swap setup in [`docs/ec2_deploy.md`](../ec2_deploy.md).

---

## 1. What Each File Does

| File | Purpose | Java / DevOps Equivalent |
| :--- | :--- | :--- |
| [`Dockerfile`](../../Dockerfile) | Packages Python 3.11 + `requirements.txt` + `pipeline/` + `config.yaml` as a non-root container whose entrypoint is `python -m pipeline.main`. | Multi-layer Java JRE Docker image running a CLI `main` class |
| [`.dockerignore`](../../.dockerignore) | Excludes `.git`, `.venv`, `.env`, `logs/`, and `tests/` from the Docker build context for fast builds and zero secret leakage into image layers. | `.dockerignore` excluding `target/`, `.env` |
| [`docker-compose.yml`](../../docker-compose.yml) | Added the one-shot `pipeline` service under `profiles: ["pipeline"]` so `docker compose up -d` leaves only Postgres & Grafana running while cron triggers `docker compose run --rm pipeline`. | Compose one-shot batch job profile |
| [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) | Runs `flake8` and `pytest` on every push/PR to `main`, then deploys to EC2 via SSH on `main` pushes (`EC2_HOST`, `EC2_USER`, `EC2_SSH_KEY`). | Jenkins / GitHub Actions CI/CD pipeline |
| [`docs/ec2_deploy.md`](../ec2_deploy.md) | Documents `t2.micro` 1 GB RAM limits, 2 GB swap creation, EC2 bootstrap, and GitHub Actions secrets. | Production deployment runbook |
| [`tests/test_deploy.py`](../../tests/test_deploy.py) | Verifies Dockerfile, Compose `pipeline` profile, and GitHub Actions workflow structure. | Infrastructure contract tests |

---

## 2. Why We Made Each Design Choice

1. **`profiles: ["pipeline"]` on the `pipeline` Compose service**:
   `postgres` and `grafana` are long-running servers (`restart: unless-stopped`). `pipeline` is a **one-shot batch job** triggered hourly by host cron. Putting `pipeline` under `profiles: ["pipeline"]` means `docker compose up -d` starts Postgres & Grafana without launching `pipeline`, while `docker compose run --rm pipeline` runs it once and removes the ephemeral container (`--rm`) so old exited containers don't fill EC2 disk!

2. **Non-root `appuser` + `PYTHONUNBUFFERED=1` in `Dockerfile`**:
   Running as a non-root user limits blast radius if a dependency has a vulnerability, and `PYTHONUNBUFFERED=1` ensures logs appear immediately in `logs/pipeline.log` instead of sitting in Python's stdout buffer.

3. **`CONTAINER_DATABASE_URL` default using `postgres:5432` in `docker-compose.yml`**:
   Inside `.env`, `DATABASE_URL` often points to `localhost:5432` for running `python -m pipeline.main` directly on the host. Inside a Docker container, `localhost` refers to the container itself, not the Postgres container! Defaulting the container's `DATABASE_URL` to `@postgres:5432` (with optional `CONTAINER_DATABASE_URL` override for RDS) avoids that classic networking trap.

4. **2 GB swap on EC2 `t2.micro`**:
   With only 1 GB physical RAM, `docker compose build` alongside Postgres + Grafana can hit OOM. A 2 GB `/swapfile` keeps builds and hourly runs stable without upgrading instance size.

---

## 3. How Data Flows (Stage 9 CI/CD & Runtime)

```text
  git push origin main
     │
     ▼
  GitHub Actions (.github/workflows/ci.yml)
     ├── Job 1 (test):   flake8 + pytest -v
     └── Job 2 (deploy): SSH to EC2 -> git pull -> docker compose up -d --build
                                                 -> docker compose --profile pipeline build pipeline
     │
     ▼  (every hour on EC2)
  host cron -> scripts/run_pipeline.sh -> docker compose run --rm pipeline
     │                                       (connects to postgres:5432 on Docker network)
     └── logs/pipeline.log
```

---

## 4. Five Interview Questions & Short Answers

1. **Why run the pipeline as a one-shot container via host cron instead of `sleep 3600` inside a persistent container or Airflow?**
   A one-shot container (`docker compose run --rm`) consumes zero RAM during the ~59 minutes between runs—critical on a 1 GB `t2.micro`—and cleans up any leaked memory automatically on exit, without needing Airflow's scheduler + webserver + worker footprint.

2. **Why put `COPY requirements.txt .` and `RUN pip install` before `COPY pipeline/` in `Dockerfile`?**
   Docker caches layers top-to-bottom. Changing Python source code in `pipeline/` invalidates only the last layers, reusing the cached dependency layer so CI/EC2 rebuilds take seconds.

3. **Why is `.env` listed in both `.gitignore` and `.dockerignore`?**
   `.gitignore` prevents secrets from entering git history, and `.dockerignore` prevents secrets on your local disk from ever being baked into a Docker image layer during `COPY`.

4. **Why does the CI deploy job depend on `needs: test` and `if: github.event_name == 'push'`?**
   Pull requests run `flake8` and `pytest` as a gate without deploying unmerged code, and broken code on `main` aborts before touching EC2.

5. **Why is adding swap important specifically on `t2.micro`?**
   `t2.micro` only has 1 GB RAM and zero default swap on Ubuntu AMIs. Without swap, temporary memory spikes during `pip`/`docker build` or Postgres checkpoints trigger immediate OOM kills.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Validate the Compose and CI/CD test suite**:
   ```powershell
   .venv\Scripts\python.exe -m pytest tests/test_deploy.py -v
   ```
   **What you should see**: All 3 deployment contract tests pass.

2. **Exercise 2 — Inspect what `docker compose` ignores via `.dockerignore`**:
   Open [.dockerignore](../../.dockerignore) and trace why `.env`, `.venv`, and `.git` are excluded before `COPY pipeline/ ./pipeline/` runs in [Dockerfile](../../Dockerfile).
