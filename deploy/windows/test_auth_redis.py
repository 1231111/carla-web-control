from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from deploy.windows import auth_redis


class RedisStartupTests(unittest.TestCase):
    def test_ready_uses_bounded_redis_ping(self):
        class Connection:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def sendall(self, value): self.sent = value
            def recv(self, _): return b"+PONG\r\n"
        with patch.object(auth_redis.socket, "create_connection", return_value=Connection()) as connect:
            self.assertTrue(auth_redis.ready())
        self.assertEqual(connect.call_args.args, (("127.0.0.1", 6379),))

    def test_authenticated_local_redis_does_not_expose_or_log_password(self):
        class Connection:
            def __init__(self): self.sent = []; self.reply = iter((b"+OK\r\n", b"+PONG\r\n"))
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def sendall(self, value): self.sent.append(value)
            def recv(self, _): return next(self.reply)
        connection = Connection()
        with patch.object(auth_redis.socket, "create_connection", return_value=connection):
            self.assertTrue(auth_redis.ready("redis://:private-value@127.0.0.1:6379/1"))
        self.assertIn(b"private-value", connection.sent[0])
        self.assertNotIn(b"private-value", connection.sent[1])

    def test_remote_redis_requires_tls_before_any_network_request(self):
        with patch.object(auth_redis.socket, "create_connection") as connect:
            with self.assertRaisesRegex(RuntimeError, "certificate-verified TLS"):
                auth_redis.ready("redis://cache.example:6379/1")
        connect.assert_not_called()

    def test_reuses_healthy_external_redis(self):
        with patch.object(auth_redis, "ready", return_value=True), \
                patch.object(auth_redis.subprocess, "run") as run:
            auth_redis.ensure(Path("workspace"))
        run.assert_not_called()

    def test_custom_endpoint_failure_does_not_start_or_reconfigure_any_service(self):
        with patch.object(auth_redis, "ready", return_value=False), \
                patch.object(auth_redis.shutil, "which") as which:
            with self.assertRaisesRegex(RuntimeError, "existing service was not changed"):
                auth_redis.ensure(Path("workspace"), url="redis://127.0.0.1:6380/2")
        which.assert_not_called()

    def test_default_starts_only_named_compose_redis_service_and_waits_for_ping(self):
        with patch.object(auth_redis, "ready", side_effect=(False, True)), \
                patch.object(auth_redis.shutil, "which", return_value="docker.exe"), \
                patch.object(auth_redis.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            auth_redis.ensure(Path("repo"))
        command = run.call_args.args[0]
        self.assertEqual(command[-3:], ["up", "-d", "auth-redis"])
        self.assertEqual(run.call_args.kwargs["cwd"], Path("repo"))

    def test_docker_failure_is_clear_and_fails_closed(self):
        with patch.object(auth_redis, "ready", return_value=False), \
                patch.object(auth_redis.shutil, "which", return_value="docker.exe"), \
                patch.object(auth_redis.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["docker"])):
            with self.assertRaisesRegex(RuntimeError, "Docker Desktop"):
                auth_redis.ensure(Path("repo"))


if __name__ == "__main__":
    unittest.main()
