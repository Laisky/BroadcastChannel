"""Exercise the real production deployment script with a fake shell/Compose host."""
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVICE = 'channel_boardcast'
IMAGE = 'ppcelery/boardcastchannel:latest'


def deploy_script(directory):
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    block = re.search(r"^          script: \|\n((?: {12}[^\n]*\n)+)", workflow, re.M)
    if block is None:
        raise AssertionError("production deploy script not found")
    return "\n".join(line[12:] for line in block.group(1).splitlines()).replace("/home/laisky/repo/VPS", str(directory))


class DeployWorkflow(unittest.TestCase):
    def run_deploy(self, *, migrated=True, wrapper=True, configured=IMAGE, config_rc=0):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "scripts").mkdir()
            (root / "configs/b1").mkdir(parents=True)
            if migrated:
                (root / "configs/b1/env-files.txt").touch()
            logs = root / "log"
            program = """#!/bin/sh
printf '%s|%s\n' "$(basename "$0")" "$*" >> "$LOG"
case " $* " in
  *" config --quiet "*)
    [ "$CONFIG_RC" = 0 ] || exit "$CONFIG_RC";;
  *" config --no-interpolate --no-env-resolution --images "*)
    printf '%s\n' "$CONFIGURED";;
  *" config --images "*)
    [ "$CONFIG_RC" = 0 ] || exit "$CONFIG_RC"
    printf '%s\n' "$CONFIGURED" | sed 's|/|<concealed by 1Password>|g';;
esac
"""
            docker = root / "docker"
            docker.write_text(program)
            docker.chmod(0o755)
            if wrapper:
                launch = root / "scripts/vps-compose"
                launch.write_text(program)
                launch.chmod(0o755)
            env = dict(os.environ, PATH=str(root) + ":" + os.environ["PATH"], LOG=str(logs), CONFIGURED=configured, CONFIG_RC=str(config_rc))
            result = subprocess.run(["sh", "-c", deploy_script(root)], env=env, text=True, capture_output=True, timeout=10)
            output = logs.read_text().splitlines() if logs.exists() else []
            return result, output

    def test_contract_workflow_uses_minimum_token_permissions(self):
        workflow = (ROOT / ".github/workflows/deployment-test.yml").read_text()
        self.assertIn("permissions:\n  contents: read\n", workflow)
        self.assertIn("persist-credentials: false", workflow)

    def test_migrated_host_uses_guarded_wrapper(self):
        result, calls = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[:4], ["vps-compose|b1 config --quiet", f"docker|compose --project-directory . -f compose/b1.yml config --no-interpolate --no-env-resolution --images {SERVICE}", f"vps-compose|b1 pull {SERVICE}", f"vps-compose|b1 up -d --no-deps --force-recreate {SERVICE}"])

    def test_mismatch_missing_wrapper_or_failed_config_never_mutates(self):
        for flags in ({"configured": "other/image:tag"}, {"configured": "${IMAGE}"}, {"wrapper": False}, {"config_rc": 1}):
            with self.subTest(flags=flags):
                result, calls = self.run_deploy(**flags)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any(" pull " in f" {x} " or " up " in f" {x} " or x.startswith("docker|pull") for x in calls), calls)

    def test_deliberately_selected_upstream_skips_fork_deploy(self):
        result, calls = self.run_deploy(configured="ghcr.io/miantiao-me/broadcastchannel:main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Upstream image is intentionally configured", result.stdout)
        self.assertEqual(calls, ["vps-compose|b1 config --quiet", f"docker|compose --project-directory . -f compose/b1.yml config --no-interpolate --no-env-resolution --images {SERVICE}"])

    def test_unmigrated_host_uses_modern_legacy_compose(self):
        result, calls = self.run_deploy(migrated=False, wrapper=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[:4], ["docker|compose --project-directory . -f compose/b1.yml config --quiet", f"docker|compose --project-directory . -f compose/b1.yml config --no-interpolate --no-env-resolution --images {SERVICE}", f"docker|compose --project-directory . -f compose/b1.yml pull {SERVICE}", f"docker|compose --project-directory . -f compose/b1.yml up -d --no-deps --force-recreate {SERVICE}"])

if __name__ == "__main__":
    unittest.main()
