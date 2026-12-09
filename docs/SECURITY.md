# Security & Cost Hygiene Checklist

Review every item below before deploying **Pipeline Pulse** to AWS EC2 or making the GitHub repository public.

---

## 1. Secrets Handling
- **Never commit `.env`**: `.env` and `.env.*` (except `.env.example`) are listed in `.gitignore` and `.dockerignore`.
- **Example placeholders only**: `.env.example` and docs use dummy placeholders (`your_openweathermap_api_key_here`, `change_me_local_only`).
- **Least-privilege file permissions on EC2**:
  ```bash
  chmod 600 ~/.env ~/pipeline-pulse/.env
  ```
- **GitHub Actions Secrets**: Store `EC2_HOST`, `EC2_USER`, and `EC2_SSH_KEY` exclusively in **GitHub Repository Settings → Secrets and variables → Actions**—never in `.github/workflows/ci.yml`.

---

## 2. Scan Git History Before Going Public

Run the built-in secret scanner before `git push` or switching a repo from private to public:

```bash
bash scripts/scan_secrets.sh
```

Or inspect the full git patch history manually:
```bash
git ls-files .env
git log --all -p | grep -E "(hooks\.slack\.com/services|BEGIN .*PRIVATE KEY|appid=[A-Za-z0-9]{20,})"
```
*(For deeper scanning across commits, you can also run `gitleaks detect --source . --verbose` if installed.)*

If a secret was ever committed in past history, **rotate/revoke the API key or webhook immediately** and rewrite history (e.g., `git filter-repo`) before making the repository public.

---

## 3. PostgreSQL Not Exposed Publicly
- In [`docker-compose.yml`](../docker-compose.yml), PostgreSQL maps `"127.0.0.1:${POSTGRES_PORT:-5432}:5432"` instead of `"5432:5432"`.
- This prevents the database from listening on `0.0.0.0` (public IP) while keeping it reachable at `localhost:5432` from the EC2 host and at `postgres:5432` inside the private Docker network.
- Replace default passwords (`POSTGRES_PASSWORD`) in `.env` before starting containers on any server.

---

## 4. Grafana Read-Only Public Demo Access
- Configured in [`docker-compose.yml`](../docker-compose.yml):
  - `GF_AUTH_ANONYMOUS_ENABLED: "true"`
  - `GF_AUTH_ANONYMOUS_ORG_ROLE: Viewer` (read-only; cannot edit panels or run ad-hoc SQL queries)
  - `GF_USERS_ALLOW_SIGN_UP: "false"`
  - `GF_SECURITY_ADMIN_PASSWORD` loaded from `.env` (change from default before exposing port `3000`)
- Dashboards are provisioned read-only (`editable: false`, `:ro` volume mounts).

---

## 5. EC2 Security Group Rules
Configure your EC2 Security Group inbound rules strictly:

| Port | Protocol | Source | Purpose |
| :--- | :--- | :--- | :--- |
| `22` | TCP | **My IP only (`<your-ip>/32`)** | SSH access (never open `0.0.0.0/0` for SSH) |
| `3000` | TCP | `0.0.0.0/0` (or your IP / reverse proxy) | Public Grafana Viewer demo (put behind Nginx + HTTPS if using a domain) |
| `5432` | TCP | **CLOSED (no inbound rule)** | PostgreSQL must never be open to the internet |

*(Note on CI/CD SSH: If GitHub Actions deploys over SSH from dynamic GitHub-hosted runner IPs, either restrict deploy via a self-hosted runner / SSM Session Manager, or temporarily allow/scope SSH only when deploying.)*

---

## 6. AWS Billing Alarm Reminder
Even on the AWS Free Tier (`t2.micro` + 30 GB EBS), accidental data transfer or running extra resources can incur charges:
1. Open **AWS Billing and Cost Management → Billing Preferences** and enable **Receive Free Tier Usage Alerts** and **Receive Billing Alerts**.
2. In **Amazon CloudWatch (`us-east-1`) → Alarms**, create an **EstimatedCharges** billing alarm for **\$5 USD** (or **\$1 USD**) notifying your email via SNS.
