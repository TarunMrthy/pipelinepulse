# AWS EC2 (`t2.micro`) Deployment Guide

## 1. Memory Limits on `t2.micro` and Adding Swap

An AWS Free Tier **`t2.micro`** instance has **1 vCPU and 1 GB of RAM**. Running PostgreSQL 16, Grafana, Docker Engine, and occasional Docker image builds concurrently can spike past 1 GB and trigger the Linux OOM (Out-Of-Memory) killer.

**Always add a 2 GB swap file before starting containers:**

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h
```

## 2. One-Time EC2 Bootstrap (Ubuntu 24.04 / 22.04)

1. Install Docker Engine & Compose plugin:
   ```bash
   sudo apt-get update
   sudo apt-get install -y docker.io docker-compose-v2 git
   sudo usermod -aG docker "$USER"
   newgrp docker
   ```
2. Clone the repository into `~/pipeline-pulse`:
   ```bash
   git clone https://github.com/<your-username>/pipeline-pulse.git ~/pipeline-pulse
   cd ~/pipeline-pulse
   ```
3. Create `.env` from `.env.example` and fill in real secrets:
   ```bash
   cp .env.example .env
   chmod 600 .env
   nano .env
   ```
   *(Use strong passwords for `POSTGRES_PASSWORD` and `GRAFANA_ADMIN_PASSWORD`, and set `OPENWEATHER_API_KEY`, `SLACK_WEBHOOK_URL`, and `HEARTBEAT_URL`.)*
4. Start PostgreSQL + Grafana and build the one-shot pipeline container:
   ```bash
   docker compose up -d
   docker compose --profile pipeline build pipeline
   ```
5. Verify a manual pipeline run:
   ```bash
   ./scripts/run_pipeline.sh
   tail -n 20 logs/pipeline.log
   ```
6. Install the hourly cron job (idempotent):
   ```bash
   ./scripts/setup_cron.sh
   crontab -l
   ```

## 3. GitHub Actions Auto-Deploy Setup

Add these 3 repository secrets under **Settings → Secrets and variables → Actions**:
- `EC2_HOST`: Public IPv4 or DNS of your EC2 instance.
- `EC2_USER`: SSH username (e.g., `ubuntu`).
- `EC2_SSH_KEY`: Private SSH key (`.pem` contents) for the deploy keypair.

Every push to `main` runs `flake8` and `pytest`, then SSHes into EC2 to `git pull` and run `docker compose up -d --build`.
