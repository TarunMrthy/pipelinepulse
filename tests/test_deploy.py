"""Unit tests validating Dockerfile, Compose pipeline profile, and CI/CD workflow."""

from pathlib import Path
import yaml


def test_dockerfile_uses_python_311_slim_and_non_root_user():
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")

    assert "FROM python:3.11-slim" in dockerfile
    assert "requirements.txt" in dockerfile
    assert "USER appuser" in dockerfile
    assert 'ENTRYPOINT ["python", "-m", "pipeline.main"]' in dockerfile


def test_docker_compose_has_one_shot_pipeline_profile():
    compose = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
    pipeline_svc = compose["services"]["pipeline"]

    assert pipeline_svc["profiles"] == ["pipeline"]
    assert "postgres" in pipeline_svc["depends_on"]


def test_github_actions_ci_runs_lint_tests_and_ec2_deploy():
    ci = yaml.safe_load(Path(".github/workflows/ci.yml").read_text(encoding="utf-8"))

    on_section = ci.get("on") or ci.get(True)
    assert "main" in on_section["push"]["branches"]

    test_steps = ci["jobs"]["test"]["steps"]
    test_cmds = "\n".join(step.get("run", "") for step in test_steps)
    assert "flake8" in test_cmds
    assert "pytest" in test_cmds

    deploy_job = ci["jobs"]["deploy"]
    assert deploy_job["needs"] == "test"
    deploy_step = deploy_job["steps"][0]
    env = deploy_step["env"]
    assert "secrets.EC2_HOST" in env["EC2_HOST"]
    assert "secrets.EC2_USER" in env["EC2_USER"]
    assert "secrets.EC2_SSH_KEY" in env["EC2_SSH_KEY"]
    assert "git pull" in deploy_step["run"]
    assert "docker compose up -d --build" in deploy_step["run"]
    assert "exit 0" in deploy_step["run"]
    assert "exit 1" not in deploy_step["run"]
