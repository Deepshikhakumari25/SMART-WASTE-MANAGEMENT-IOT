"""MQTT authentication and ACL tests against an isolated Mosquitto container.

The project's development broker is not touched: a throw-away container is
started from the shipped ``mosquitto.secure.conf`` + ``acl`` files with
randomly generated passwords, all checks run inside it, and it is removed
afterwards. TLS is not part of this profile, so no production security claim is
made for the network transport.
"""

from __future__ import annotations

import secrets
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MOSQUITTO_DIR = ROOT / "infrastructure" / "mosquitto"
IMAGE = "eclipse-mosquitto:2"


def _docker_ready() -> bool:
    try:
        return (
            subprocess.run(
                ["docker", "info"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
            ).returncode
            == 0
            and subprocess.run(
                ["docker", "image", "inspect", IMAGE],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
            ).returncode
            == 0
        )
    except Exception:
        return False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _docker_ready(), reason="Docker or the eclipse-mosquitto:2 image is unavailable"),
]

BACKEND_USER = "smartwaste-backend"
SIMULATOR_USER = "smartwaste-simulator"
DEVICE_USER = "BIN101"


def _add_user(workdir: str, user: str, password: str, *, create: bool) -> None:
    args = [
        "docker", "run", "--rm", "-i",
        "--mount", f"type=bind,source={workdir},target=/work",
        "--entrypoint", "mosquitto_passwd", IMAGE,
    ]
    if create:
        args.append("-c")
    args += ["/work/passwd", user]
    result = subprocess.run(
        args, input=f"{password}\n{password}\n", capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr


def _exec(name: str, *args: str, timeout: float = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "exec", name, *args], capture_output=True, text=True, timeout=timeout
    )


def _pub(name: str, user: str, password: str, topic: str, payload: str):
    return _exec(
        name,
        "mosquitto_pub", "-h", "127.0.0.1", "-u", user, "-P", password,
        "-t", topic, "-m", payload, "-q", "1",
    )


def _denied_publish(name: str, user: str, password: str, topic: str) -> str:
    """MQTT v5 exposes the PUBACK reason code ("Not authorized") in the output."""
    result = _exec(
        name,
        "mosquitto_pub", "-V", "mqttv5", "-h", "127.0.0.1", "-u", user,
        "-P", password, "-t", topic, "-m", "denied", "-q", "1",
    )
    return (result.stdout or "") + (result.stderr or "")


def _wait_for_delivery(name: str, password: str, publish) -> str:
    """Subscribe as the backend user, publish, and return the received payload."""
    for _ in range(3):
        subscriber = subprocess.Popen(
            [
                "docker", "exec", name,
                "mosquitto_sub", "-h", "127.0.0.1", "-u", BACKEND_USER, "-P", password,
                "-t", "smartwaste/bin/+/data", "-C", "1", "-W", "8",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.8)
        publish()
        try:
            out, _ = subscriber.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            subscriber.kill()
            continue
        if out.strip():
            return out.strip()
    return ""


@pytest.fixture(scope="session")
def secure_broker():
    workdir = tempfile.mkdtemp(prefix="smartwaste-mqtt-sec-")
    name = f"smartwaste-mqtt-sec-{uuid.uuid4().hex[:8]}"
    passwords = {
        BACKEND_USER: secrets.token_urlsafe(18),
        SIMULATOR_USER: secrets.token_urlsafe(18),
        DEVICE_USER: secrets.token_urlsafe(18),
    }
    try:
        (Path(workdir) / "mosquitto.conf").write_text(
            (MOSQUITTO_DIR / "mosquitto.secure.conf").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (Path(workdir) / "acl").write_text(
            (MOSQUITTO_DIR / "acl").read_text(encoding="utf-8"), encoding="utf-8"
        )
        for index, (user, password) in enumerate(passwords.items()):
            _add_user(workdir, user, password, create=index == 0)
        # mosquitto_passwd creates a root-only file; the broker runs as mosquitto.
        subprocess.run(
            [
                "docker", "run", "--rm",
                "--mount", f"type=bind,source={workdir},target=/work",
                "--entrypoint", "chmod", IMAGE, "644", "/work/passwd",
            ],
            check=True, capture_output=True, timeout=60,
        )

        started = subprocess.run(
            [
                "docker", "run", "-d", "--rm", "--name", name,
                "--mount", f"type=bind,source={workdir},target=/mosquitto/config",
                IMAGE,
            ],
            capture_output=True, text=True, timeout=120,
        )
        assert started.returncode == 0, started.stderr

        deadline = time.time() + 25
        while time.time() < deadline:
            if _exec(name, "nc", "-z", "127.0.0.1", "1883").returncode == 0:
                break
            time.sleep(0.3)
        else:
            raise AssertionError(f"broker did not start:\n{_logs(name)}")
        yield name, passwords
    finally:
        subprocess.run(
            ["docker", "rm", "-f", name], capture_output=True, text=True, timeout=60
        )
        import shutil

        shutil.rmtree(workdir, ignore_errors=True)


class TestMqttSecurity:
    def test_anonymous_access_is_refused(self, secure_broker):
        name, _ = secure_broker
        result = _exec(name, "mosquitto_pub", "-h", "127.0.0.1", "-t", "smartwaste/bin/BIN001/data", "-m", "x", "-q", "1")
        assert result.returncode != 0

    def test_wrong_password_is_refused(self, secure_broker):
        name, _ = secure_broker
        result = _pub(name, BACKEND_USER, "definitely-wrong-password", "smartwaste/bin/BIN001/data", "x")
        assert result.returncode != 0

    def test_authorized_publish_and_subscribe(self, secure_broker):
        name, passwords = secure_broker
        received = _wait_for_delivery(
            name,
            passwords[BACKEND_USER],
            lambda: _pub(name, SIMULATOR_USER, passwords[SIMULATOR_USER], "smartwaste/bin/BIN001/data", "hello-mqtt"),
        )
        assert received == "hello-mqtt"

    def test_simulator_cannot_publish_outside_its_topics(self, secure_broker):
        name, passwords = secure_broker
        output = _denied_publish(
            name, SIMULATOR_USER, passwords[SIMULATOR_USER], f"other/denied-{uuid.uuid4().hex[:8]}"
        )
        assert "Not authorized" in output, output

    def test_device_user_is_limited_to_its_own_bin_topics(self, secure_broker):
        name, passwords = secure_broker
        own = _wait_for_delivery(
            name,
            passwords[BACKEND_USER],
            lambda: _pub(name, DEVICE_USER, passwords[DEVICE_USER], f"smartwaste/bin/{DEVICE_USER}/data", "own-bin"),
        )
        assert own == "own-bin"

        output = _denied_publish(
            name, DEVICE_USER, passwords[DEVICE_USER], "smartwaste/bin/BIN999/data"
        )
        assert "Not authorized" in output, output

