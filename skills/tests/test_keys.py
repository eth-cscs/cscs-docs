"""Tests of skills/cscs-api-keys/scripts/keys.py.

    python3 -m unittest discover -s skills/tests

keys.py is run as a user would run it, with a temporary XDG_CONFIG_HOME and a
token endpoint on this computer in place of the CSCS identity provider.
"""

import base64
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
KEYS = os.path.join(os.path.dirname(HERE), "cscs-api-keys", "scripts", "keys.py")

CLIENT_ID = "the-consumer-key"
CLIENT_SECRET = "the-consumer-secret-3f9a"
TOKEN = "the-access-token-77c1"


class Endpoint(http.server.BaseHTTPRequestHandler):
    """A token endpoint that accepts one pair of keys, and counts its requests."""

    def do_POST(self):
        self.server.requests += 1
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:%d/token" % self.server.server_port)
            self.end_headers()
            return
        expected = "Basic " + base64.b64encode(
            ("%s:%s" % (CLIENT_ID, CLIENT_SECRET)).encode()).decode()
        if self.headers.get("Authorization") == expected:
            status, answer = 200, {"access_token": TOKEN, "expires_in": 300,
                                   "token_type": "Bearer", "scope": "firecrest-v2 profile"}
        else:
            status, answer = 401, {"error": "unauthorized_client",
                                   "error_description": "Invalid client or Invalid client credentials"}
        body = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Keys(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), Endpoint)
        cls.server.requests = 0
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.daemon = True
        cls.thread.start()
        cls.url = "http://127.0.0.1:%d" % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        # The real path: on macOS the temporary directory is behind a symbolic link.
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.config = os.path.join(self.tmp, "config")
        self.directory = os.path.join(self.config, "cscs", "api-keys")
        self.path = os.path.join(self.directory, "default.env")
        self.server.requests = 0
        self.outputs = []

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def keys(self, *args, **kwargs):
        """Run keys.py: its exit code, and its output with stderr."""
        env = dict(os.environ, XDG_CONFIG_HOME=kwargs.get("config", self.config),
                   CSCS_TOKEN_URL=kwargs.get("url", self.url + "/token"))
        result = subprocess.run([sys.executable, KEYS] + list(args), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True)
        self.outputs.append(result.stdout)
        return result.returncode, result.stdout

    def store(self, client_id=CLIENT_ID, client_secret=CLIENT_SECRET, name="default"):
        """What the user does: paste the keys into the file that init created."""
        self.assertEqual(self.keys("init", name)[0], 0)
        path = os.path.join(self.directory, name + ".env")
        with open(path, "a") as f:
            f.write("CSCS_CLIENT_ID=%s\nCSCS_CLIENT_SECRET=%s\n" % (client_id, client_secret))
        return path

    def assertRefused(self, command, message):
        code, output = self.keys(*command)
        self.assertEqual(code, 1, output)
        self.assertIn("refused: ", output)
        self.assertIn(message, output)
        return output

    def mode(self, path):
        return os.lstat(path).st_mode & 0o777

    # init

    def test_init_creates_the_directory_and_the_file_with_safe_modes(self):
        code, output = self.keys("init")
        self.assertEqual(code, 0, output)
        self.assertEqual(output, "created: %s\n" % self.path)
        self.assertEqual(self.mode(self.directory), 0o700)
        self.assertEqual(self.mode(self.path), 0o600)
        with open(self.path) as f:
            content = f.read()
        self.assertIn("\nCSCS_CLIENT_ID=\nCSCS_CLIENT_SECRET=\n", content)

    def test_init_ignores_the_umask(self):
        script = "import os, sys, runpy; os.umask(0); sys.argv = [%r, 'init']; " \
                 "runpy.run_path(%r, run_name='__main__')" % (KEYS, KEYS)
        env = dict(os.environ, XDG_CONFIG_HOME=self.config)
        subprocess.run([sys.executable, "-c", script], env=env, check=True,
                       stdout=subprocess.PIPE)
        self.assertEqual(self.mode(self.directory), 0o700)
        self.assertEqual(self.mode(self.path), 0o600)

    def test_init_does_not_overwrite(self):
        self.store()
        with open(self.path) as f:
            before = f.read()
        code, output = self.keys("init")
        self.assertEqual(code, 0, output)
        self.assertEqual(output, "exists, not changed: %s\n" % self.path)
        with open(self.path) as f:
            self.assertEqual(f.read(), before)

    def test_init_does_not_change_the_mode_of_an_existing_file(self):
        self.store()
        os.chmod(self.path, 0o644)
        self.assertRefused(["init"], "has mode 644, and must be 600")
        self.assertEqual(self.mode(self.path), 0o644)

    def test_name_cannot_leave_the_directory(self):
        for name in ("../other", "a/b", ".hidden", ""):
            self.assertRefused(["init", name], "is not a name for a key file")
        self.assertFalse(os.path.exists(self.directory))

    # check

    def test_check_accepts_what_init_created(self):
        self.keys("init")
        code, output = self.keys("check")
        self.assertEqual(code, 0, output)
        self.assertIn("CSCS_CLIENT_ID:      empty", output)
        self.assertIn("CSCS_CLIENT_SECRET:  empty", output)
        self.store()
        code, output = self.keys("check")
        self.assertEqual(code, 0, output)
        self.assertIn("CSCS_CLIENT_ID:      filled in", output)
        self.assertIn("CSCS_CLIENT_SECRET:  filled in", output)

    def test_check_accepts_a_read_only_file(self):
        self.store()
        os.chmod(self.path, 0o400)
        self.assertEqual(self.keys("check")[0], 0)

    def test_check_refuses_a_missing_file(self):
        output = self.assertRefused(["check"], "%s does not exist" % self.path)
        self.assertIn("fix:     %s init default" % KEYS, output)

    def test_check_refuses_a_file_that_others_can_read(self):
        self.store()
        for mode in (0o644, 0o640, 0o604, 0o660, 0o700):
            os.chmod(self.path, mode)
            output = self.assertRefused(["check"], "%s has mode %03o, and must be 600"
                                        % (self.path, mode))
            self.assertIn("fix:     chmod 600 %s" % self.path, output)

    def test_check_refuses_a_directory_that_others_can_read(self):
        self.store()
        os.chmod(self.directory, 0o755)
        output = self.assertRefused(["check"], "%s has mode 755, and must be 700" % self.directory)
        self.assertIn("fix:     chmod 700 %s" % self.directory, output)

    def test_check_reports_every_problem(self):
        self.store()
        os.chmod(self.directory, 0o755)
        os.chmod(self.path, 0o644)
        output = self.assertRefused(["check"], "has mode 755")
        self.assertIn("has mode 644", output)

    def test_check_refuses_a_symbolic_link(self):
        self.store()
        target = os.path.join(self.tmp, "elsewhere.env")
        os.rename(self.path, target)
        os.symlink(target, self.path)
        output = self.assertRefused(["check"], "is a symbolic link, and must be a regular file")
        self.assertIn("fix:     mv -f %s %s" % (target, self.path), output)

    def test_check_refuses_a_file_inside_a_git_repository(self):
        self.keys_in_repository()
        repository = os.path.join(self.tmp, "repository")
        self.assertRefused(["init"], "is inside the git repository %s" % repository)
        self.assertRefused(["check"], "is inside the git repository %s" % repository)

    def keys_in_repository(self):
        repository = os.path.join(self.tmp, "repository")
        os.makedirs(os.path.join(repository, ".git"))
        self.config = os.path.join(repository, "config")
        self.directory = os.path.join(self.config, "cscs", "api-keys")
        self.path = os.path.join(self.directory, "default.env")

    # list

    def test_list_without_keys(self):
        code, output = self.keys("list")
        self.assertEqual(code, 0, output)
        self.assertEqual(output, "no key files in %s\n" % self.directory)

    def test_list_gives_the_state_of_each_file(self):
        self.store()
        self.keys("init", "empty")
        os.chmod(self.store(name="open"), 0o644)
        code, output = self.keys("list")
        self.assertEqual(code, 1, output)
        self.assertIn("default: ok, filled in\n", output)
        self.assertIn("empty: ok, CSCS_CLIENT_ID and CSCS_CLIENT_SECRET empty\n", output)
        self.assertIn("open: refused\n", output)
        self.assertIn("open.env has mode 644", output)

    # verify and exec

    def test_verify_reports_the_scope_and_the_lifetime(self):
        self.store()
        code, output = self.keys("verify")
        self.assertEqual(code, 0, output)
        self.assertIn("ok:      the keys in %s get an access token" % self.path, output)
        self.assertIn("scope:   firecrest-v2 profile", output)
        self.assertIn("expires: after 300 seconds", output)

    def test_verify_accepts_quoted_values_and_export(self):
        self.keys("init")
        with open(self.path, "w") as f:
            f.write("export CSCS_CLIENT_ID='%s'\n CSCS_CLIENT_SECRET = \"%s\" \n"
                    % (CLIENT_ID, CLIENT_SECRET))
        self.assertEqual(self.keys("verify")[0], 0)

    def test_verify_reports_the_error_of_the_identity_provider(self):
        self.store(client_secret="wrong-secret-51d0")
        code, output = self.keys("verify")
        self.assertEqual(code, 1, output)
        self.assertIn("Invalid client or Invalid client credentials (HTTP 401)", output)
        self.assertNotIn("wrong-secret-51d0", output)

    def test_verify_reports_an_endpoint_that_does_not_answer(self):
        self.store()
        code, output = self.keys("verify", url="http://127.0.0.1:1/token")
        self.assertEqual(code, 1, output)
        self.assertIn("failed:  no answer from http://127.0.0.1:1/token", output)

    def test_keys_are_not_sent_to_a_redirect(self):
        self.store()
        code, output = self.keys("verify", url=self.url + "/redirect")
        self.assertEqual(code, 1, output)
        self.assertEqual(self.server.requests, 1)

    def test_keys_are_not_sent_without_https(self):
        self.store()
        code, output = self.keys("verify", url="http://example.invalid/token")
        self.assertEqual(code, 1, output)
        self.assertIn("the keys are only sent over https", output)
        self.assertEqual(self.server.requests, 0)

    def test_empty_values_are_refused_before_any_request(self):
        self.keys("init")
        for command in (["verify"], ["exec", "--", "true"]):
            output = self.assertRefused(command, "CSCS_CLIENT_SECRET is empty in %s" % self.path)
            self.assertIn("CSCS_CLIENT_ID is empty", output)
        self.assertEqual(self.server.requests, 0)

    def test_wrong_permissions_are_refused_before_any_request(self):
        self.store()
        marker = os.path.join(self.tmp, "ran")
        commands = (["verify"], ["exec", "--", "touch", marker])

        os.chmod(self.path, 0o644)
        for command in commands:
            self.assertRefused(command, "has mode 644")
        os.chmod(self.path, 0o600)

        os.chmod(self.directory, 0o755)
        for command in commands:
            self.assertRefused(command, "has mode 755")
        os.chmod(self.directory, 0o700)

        target = os.path.join(self.tmp, "elsewhere.env")
        os.rename(self.path, target)
        os.symlink(target, self.path)
        for command in commands:
            self.assertRefused(command, "is a symbolic link")

        self.assertEqual(self.server.requests, 0)
        self.assertFalse(os.path.exists(marker))

    def test_keys_in_a_git_repository_are_refused_before_any_request(self):
        self.keys_in_repository()
        self.keys("init")
        with open(self.path, "a") as f:
            f.write("CSCS_CLIENT_ID=%s\nCSCS_CLIENT_SECRET=%s\n" % (CLIENT_ID, CLIENT_SECRET))
        for command in (["verify"], ["exec", "--", "true"]):
            self.assertRefused(command, "is inside the git repository")
        self.assertEqual(self.server.requests, 0)

    def test_exec_gives_the_keys_and_a_token_to_the_command(self):
        self.store()
        out = os.path.join(self.tmp, "out")
        code, output = self.keys(
            "exec", "--", "sh", "-c",
            'printf "%s\\n" "$CSCS_CLIENT_ID" "$CSCS_CLIENT_SECRET" "$CSCS_ACCESS_TOKEN" '
            '"$CSCS_TOKEN_URL" > "$1"', "sh", out)
        self.assertEqual(code, 0, output)
        self.assertEqual(output, "")
        with open(out) as f:
            self.assertEqual(f.read().split(),
                             [CLIENT_ID, CLIENT_SECRET, TOKEN, self.url + "/token"])

    def test_exec_takes_a_name_and_passes_options_to_the_command(self):
        self.store(name="other")
        code, output = self.keys("exec", "other", "--", "sh", "-c", "exit 7")
        self.assertEqual(code, 7, output)
        code, output = self.keys("exec", "other", "--", "echo", "--help", "-h")
        self.assertEqual((code, output), (0, "--help -h\n"))

    def test_exec_returns_the_exit_code_of_the_command(self):
        self.store()
        self.assertEqual(self.keys("exec", "--", "false")[0], 1)
        code, output = self.keys("exec", "--", "no-such-command-of-keys-py")
        self.assertEqual(code, 1)
        self.assertIn("failed:  no-such-command-of-keys-py", output)

    def test_exec_needs_a_command(self):
        self.store()
        for command in (["exec"], ["exec", "--"], ["exec", "true"], ["exec", "a", "b", "--", "true"]):
            self.assertEqual(self.keys(*command)[0], 2)
        self.assertEqual(self.server.requests, 0)

    # the promise of the skill

    def test_no_command_prints_the_secret_or_the_token(self):
        self.store()
        self.keys("init")
        self.keys("check")
        self.keys("list")
        self.keys("verify")
        self.keys("exec", "--", "true")
        self.keys("verify", url=self.url + "/redirect")
        self.keys("verify", url="http://127.0.0.1:1/token")
        os.chmod(self.path, 0o644)
        self.keys("check")
        self.keys("list")
        self.keys("verify")
        self.keys("exec", "--", "true")
        self.assertEqual(len(self.outputs), 12)
        for output in self.outputs:
            self.assertNotIn(CLIENT_SECRET, output)
            self.assertNotIn(TOKEN, output)
            self.assertNotIn("Traceback", output)

    def test_self_test_does_not_touch_the_keys_of_the_user(self):
        code, output = self.keys("self-test")
        self.assertEqual((code, output), (0, "self-test passed\n"))
        self.assertFalse(os.path.exists(self.config))


if __name__ == "__main__":
    unittest.main()
