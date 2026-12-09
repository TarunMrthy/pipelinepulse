# Stage 10 Walkthrough — Showcase Docs, `Makefile`, Demo Script, and Security

In Stage 10, we polished the public-facing documentation and developer workflow: [`Makefile`](../../Makefile), [`README.md`](../../README.md), [`docs/DEMO.md`](../DEMO.md), [`docs/SECURITY.md`](../SECURITY.md), and [`scripts/scan_secrets.sh`](../../scripts/scan_secrets.sh).

---

## 1. What Each File Does

| File | Purpose | Java / DevOps Equivalent |
| :--- | :--- | :--- |
| [`Makefile`](../../Makefile) | Provides 5 one-word developer shortcuts (`up`, `down`, `test`, `lint`, `demo-faults`) that auto-detect `.venv`. | Maven/Gradle task shortcuts (`mvn test`, `./gradlew check`) |
| [`README.md`](../../README.md) | Portfolio front page: CI badge, 1-line pitch, problem statement, Mermaid architecture diagram, quick start, design decisions, failure drill table, limitations, and future improvements. | Project `README.md` |
| [`docs/DEMO.md`](../DEMO.md) | Timed 2-minute live demo script with exact talking points and terminal commands. | Live demo script |
| [`docs/SECURITY.md`](../SECURITY.md) | Covers `.env` hygiene, secret scanning, localhost-only Postgres binding, Grafana read-only Viewer mode, EC2 Security Group rules (SSH from My IP only), and AWS billing alarms. | Security & compliance checklist |
| [`scripts/scan_secrets.sh`](../../scripts/scan_secrets.sh) | Scans git history (`git log --all -p`) and tracked files to ensure `.env`, Slack webhooks, private keys, or API keys are never leaked. | Pre-release secret scanner |
| [`tests/test_docs_and_makefile.py`](../../tests/test_docs_and_makefile.py) | Verifies `Makefile` TAB syntax, required `README.md` / `SECURITY.md` / `DEMO.md` sections, and that `BUILD_LOG.md` stays an empty template. | Documentation & build contract tests |

---

## 2. Why We Made Each Design Choice

1. **Mermaid diagram directly in `README.md`**:
   GitHub renders ```` ```mermaid ```` natively in the browser without external image binaries—easy to keep synced as architecture evolves.

2. **Real `TAB` characters enforced in `Makefile` + tested in pytest**:
   GNU `make` fails with `missing separator` if recipes use 4 spaces instead of a TAB. Checking this in `tests/test_docs_and_makefile.py` guarantees `make test` and `make up` never break after future edits.

3. **Dedicated `scripts/scan_secrets.sh` before going public**:
   Deleting `.env` from disk doesn't remove a secret if it was accidentally committed in an earlier commit. Scanning `git log --all -p` catches secrets anywhere in commit history.

---

## 3. How Everything Fits Together (Showcase Flow)

```text
  Reviewer opens README.md
     ├── Understands problem + Mermaid architecture in 15 seconds
     ├── Copies .env.example -> .env and runs `make up`
     ├── Runs `make test` + `make lint` + `make demo-faults`
     └── Follows docs/DEMO.md + docs/SECURITY.md for live demo & safe EC2 deploy
```

---

## 4. Five Interview Questions & Short Answers

1. **If you accidentally committed `.env` two commits ago and then deleted it, is it safe to make the repo public?**
   No—Git keeps the old commit in history. You must rotate the leaked credentials immediately and scrub git history (or start a clean history) before making the repo public.

2. **Why is SSH on EC2 restricted to `My IP only`, while Grafana port `3000` can be public?**
   SSH grants shell access to the host (high blast radius), whereas Grafana is configured with anonymous `Viewer` read-only access, sign-up disabled, and `editable: false`.

3. **Why keep `BUILD_LOG.md` as an empty template in the repository?**
   It gives you a structured place to record real bugs and fixes during deployment and demos—interviewers love hearing authentic "what broke and how I fixed it" stories.

4. **Why does `Makefile` require TAB indentation instead of spaces?**
   By POSIX/GNU Make specification, recipe lines must begin with an ASCII horizontal tab (`\t`), otherwise `make` aborts with `missing separator`.

5. **What is the single biggest limitation of this architecture at higher scale, and how would you address it?**
   Single-node Postgres on `t2.micro` has no automated failover or horizontal scaling; switching `DATABASE_URL` to managed Amazon RDS Multi-AZ with Alembic migrations solves both with zero Python changes.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Run the Stage 10 documentation & Makefile checks**:
   ```powershell
   .venv\Scripts\python.exe -m pytest tests/test_docs_and_makefile.py -v
   ```
   **What you should see**: All 4 checks pass.

2. **Exercise 2 — Walk through `docs/DEMO.md` out loud with a 2-minute timer**:
   Open [docs/DEMO.md](../DEMO.md) and time yourself running `make test`, `make lint`, and `.venv\Scripts\python.exe -m pipeline.main --inject-fault out_of_range` while reading the talking points.
