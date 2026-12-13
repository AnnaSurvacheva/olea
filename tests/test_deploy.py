import os
import subprocess
from pathlib import Path


def test_failed_pre_migration_backup_restarts_only_previous_services(
    tmp_path: Path,
) -> None:
    deploy = Path(__file__).resolve().parents[1] / "deploy" / "deploy.sh"
    infra_env = tmp_path / "infra.env"
    app_env = tmp_path / "app.env"
    infra_env.touch()
    app_env.touch()
    state = tmp_path / "state"
    state.mkdir()
    active = state / "active-image"
    repository = "registry.example/olea"
    previous = f"{repository}@sha256:{'a' * 64}\n"
    active.write_text(previous)
    calls = tmp_path / "docker-calls"
    docker = tmp_path / "docker"
    docker.write_text(
        """#!/bin/sh
printf '%s\\n' "$*" >> "$TEST_DOCKER_CALLS"
case "$*" in
  'image inspect '*) printf '%s@sha256:%064d\\n' "$DEPLOY_IMAGE_REPOSITORY" 0 ;;
  *'SELECT EXISTS'*) printf 't\\n' ;;
  *' ps --services --status running '*) printf 'app\\nworker\\n' ;;
esac
"""
    )
    docker.chmod(0o700)
    result = subprocess.run(
        ["bash", str(deploy), f"sha-{'b' * 40}"],
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "TEST_DOCKER_CALLS": str(calls),
            "DEPLOY_IMAGE_REPOSITORY": repository,
            "DEPLOY_ENV_FILE": str(infra_env),
            "DEPLOY_APP_ENV_FILE": str(app_env),
            "DEPLOY_STATE_DIR": str(state),
            "DEPLOY_WAIT_TIMEOUT": "15",
            "BACKUP_CONFIG_FILE": str(tmp_path / "absent"),
            "BACKUP_RECIPIENT_CERT": str(tmp_path / "absent.pem"),
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 1
    assert "Migration cancelled" in result.stderr
    history = calls.read_text()
    assert " stop caddy app beat worker\n" in history
    assert " start --wait --wait-timeout 15 app worker\n" in history
    assert " run --rm --no-deps migrate" not in history
    assert active.read_text() == previous
