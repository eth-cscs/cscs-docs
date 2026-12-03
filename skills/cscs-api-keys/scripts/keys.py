#!/usr/bin/env python3
"""Store, check and use the API keys of the CSCS Developer Portal.

    keys.py init [name]              create an empty key file, and print its path
    keys.py check [name]             check the permissions of a key file
    keys.py verify [name]            check that the keys get an access token
    keys.py exec [name] -- command   run a command with the keys and a token
    keys.py list                     list the key files

The keys of one application of the Developer Portal are kept in

    $XDG_CONFIG_HOME/cscs/api-keys/<name>.env      (~/.config if it is not set)

The name is "default" if it is not given. The directory has mode 700 and the
file mode 600. A key file whose permissions are wrong is not read: the command
says what is wrong, and which command fixes it.

No command prints the Consumer Secret or an access token.

Python 3.6 or later, standard library only.
"""

import argparse
import base64
import json
import os
import pwd
import re
import shlex
import stat
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

# The realm of the CSCS identity provider that the keys of the Developer Portal belong to.
TOKEN_URL = "https://auth.cscs.ch/auth/realms/firecrest-clients/protocol/openid-connect/token"
# Overrides TOKEN_URL, for tests.
TOKEN_URL_VARIABLE = "CSCS_TOKEN_URL"
CLIENT_ID = "CSCS_CLIENT_ID"
CLIENT_SECRET = "CSCS_CLIENT_SECRET"
ACCESS_TOKEN = "CSCS_ACCESS_TOKEN"
# What the Developer Portal calls the value of each variable.
PORTAL_NAMES = {CLIENT_ID: "Consumer Key", CLIENT_SECRET: "Consumer Secret"}

DEFAULT = "default"
# A name cannot leave the directory of the keys.
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SUFFIX = ".env"
DIR_MODE = 0o700
FILE_MODE = 0o600
FILE_MODES = (0o600, 0o400)
TIMEOUT = 30

TEMPLATE = """\
# API keys of an application of the CSCS Developer Portal, https://developer.cscs.ch
# Paste each value directly after the = sign, without spaces or quotes.
# These keys are personal: keep this file at mode 600, and do not copy or share it.
%s=
%s=
""" % (CLIENT_ID, CLIENT_SECRET)


class Refused(Exception):
    """The keys are not used. problems is a list of (what is wrong, how to fix it)."""

    def __init__(self, problems):
        Exception.__init__(self)
        self.problems = problems


class Failed(Exception):
    pass


def refuse(message, fix=None):
    return Refused([(message, fix)])


def report(problems, out=sys.stderr):
    for message, fix in problems:
        out.write("refused: %s\n" % message)
        if fix:
            out.write("fix:     %s\n" % fix)


def script():
    return shlex.quote(os.path.abspath(__file__))


def keys_dir():
    config = os.environ.get("XDG_CONFIG_HOME", "")
    if not os.path.isabs(config):
        config = os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(config, "cscs", "api-keys")


def key_file(name):
    if not NAME.match(name):
        raise refuse("%r is not a name for a key file: use letters, digits, '.', '_' and '-'" % name)
    return os.path.join(keys_dir(), name + SUFFIX)


def user():
    try:
        return pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        return str(os.geteuid())


def repository(directory):
    """The git repository that directory is in, or None."""
    path = os.path.realpath(directory)
    while True:
        if os.path.lexists(os.path.join(path, ".git")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def file_problems(path, status):
    """What is wrong with a key file, from the result of lstat or fstat."""
    quoted = shlex.quote(path)
    if stat.S_ISLNK(status.st_mode):
        return [("%s is a symbolic link, and must be a regular file" % path,
                 "mv -f %s %s" % (shlex.quote(os.path.realpath(path)), quoted))]
    if not stat.S_ISREG(status.st_mode):
        return [("%s is not a regular file" % path, None)]
    problems = []
    if status.st_uid != os.geteuid():
        problems.append(("%s is not owned by %s" % (path, user()),
                         "sudo chown %s %s" % (shlex.quote(user()), quoted)))
    mode = stat.S_IMODE(status.st_mode)
    if mode not in FILE_MODES:
        problems.append(("%s has mode %03o, and must be %03o" % (path, mode, FILE_MODE),
                         "chmod %03o %s" % (FILE_MODE, quoted)))
    return problems


def inspect(name):
    """What is wrong with the permissions of the key file of name: empty if nothing is."""
    path = key_file(name)
    directory = os.path.dirname(path)
    quoted = shlex.quote(directory)
    create = "%s init %s" % (script(), name)
    try:
        status = os.lstat(directory)
    except OSError:
        return [("%s does not exist" % path, create)]
    problems = []
    if not stat.S_ISDIR(status.st_mode):
        return [("%s is not a directory" % directory, None)]
    if status.st_uid != os.geteuid():
        problems.append(("%s is not owned by %s" % (directory, user()),
                         "sudo chown %s %s" % (shlex.quote(user()), quoted)))
    mode = stat.S_IMODE(status.st_mode)
    if mode != DIR_MODE:
        problems.append(("%s has mode %03o, and must be %03o" % (directory, mode, DIR_MODE),
                         "chmod %03o %s" % (DIR_MODE, quoted)))
    inside = repository(directory)
    if inside:
        problems.append(("%s is inside the git repository %s" % (directory, inside),
                         "keep the keys outside of any repository"))
    try:
        status = os.lstat(path)
    except OSError:
        return problems + [("%s does not exist" % path, create)]
    return problems + file_problems(path, status)


def parse(text):
    """The NAME=value lines of a key file."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


def read(name):
    """The values of the key file of name. Refused if its permissions are wrong."""
    problems = inspect(name)
    if problems:
        raise Refused(problems)
    path = key_file(name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as error:
        raise refuse("%s cannot be read: %s" % (path, error.strerror))
    with os.fdopen(fd, "rb") as f:
        # The file that is read is the file that was checked.
        problems = file_problems(path, os.fstat(f.fileno()))
        if problems:
            raise Refused(problems)
        return parse(f.read().decode("utf-8", "replace"))


def keys(name):
    """The Consumer Key and Consumer Secret of name. Refused if one is missing."""
    values = read(name)
    path = key_file(name)
    problems = [("%s is empty in %s" % (variable, path),
                 "open the file in an editor, and paste the %s after %s="
                 % (PORTAL_NAMES[variable], variable))
                for variable in (CLIENT_ID, CLIENT_SECRET) if not values.get(variable)]
    if problems:
        raise Refused(problems)
    return values[CLIENT_ID], values[CLIENT_SECRET]


def token_url():
    url = os.environ.get(TOKEN_URL_VARIABLE) or TOKEN_URL
    parts = urllib.parse.urlsplit(url)
    local = parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")
    if parts.scheme != "https" and not local:
        raise refuse("%s is %s: the keys are only sent over https" % (TOKEN_URL_VARIABLE, url),
                     "unset %s" % TOKEN_URL_VARIABLE)
    return url


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The keys are sent to the token endpoint, and nowhere else."""

    def redirect_request(self, *args, **kwargs):
        return None


def request_token(client_id, client_secret):
    """The response of the identity provider to the keys, which contains an access token."""
    url = token_url()
    basic = base64.b64encode(("%s:%s" % (client_id, client_secret)).encode()).decode()
    request = urllib.request.Request(
        url, data=b"grant_type=client_credentials", method="POST",
        headers={"Authorization": "Basic " + basic,
                 "Content-Type": "application/x-www-form-urlencoded",
                 "Accept": "application/json"})

    def clean(text):
        return str(text).replace(client_secret, "<secret>")[:300]

    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        try:
            answer = json.loads(error.read().decode("utf-8", "replace"))
            reason = answer.get("error_description") or answer.get("error")
        except (ValueError, AttributeError, OSError):
            reason = None
        raise Failed("the identity provider did not accept the keys: %s (HTTP %d)"
                     % (clean(reason or error.reason), error.code))
    except (urllib.error.URLError, OSError) as error:
        raise Failed("no answer from %s: %s" % (url, clean(getattr(error, "reason", error))))
    try:
        answer = json.loads(body.decode("utf-8", "replace"))
        if not answer["access_token"]:
            raise KeyError
    except (ValueError, KeyError, TypeError):
        raise Failed("the answer of %s contains no access token" % url)
    return answer


def filled(name):
    """Which of the two values are filled in, without the values."""
    values = read(name)
    return [(variable, bool(values.get(variable))) for variable in (CLIENT_ID, CLIENT_SECRET)]


def command_init(name):
    path = key_file(name)
    directory = os.path.dirname(path)
    if not os.path.lexists(directory):
        os.makedirs(directory, mode=DIR_MODE)
        os.chmod(directory, DIR_MODE)
    if os.path.lexists(path):
        print("exists, not changed: %s" % path)
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, FILE_MODE)
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), FILE_MODE)
            f.write(TEMPLATE)
        print("created: %s" % path)
    problems = inspect(name)
    if problems:
        raise Refused(problems)
    return 0


def command_check(name):
    values = filled(name)
    print("ok:      %s has the right owner and permissions" % key_file(name))
    for variable, is_filled in values:
        print("%s %s" % ((variable + ":").ljust(20), "filled in" if is_filled else "empty"))
    return 0


def command_verify(name):
    answer = request_token(*keys(name))
    print("ok:      the keys in %s get an access token" % key_file(name))
    print("scope:   %s" % answer.get("scope", "(none)"))
    print("expires: after %s seconds" % answer.get("expires_in", "an unknown number of"))
    return 0


def command_exec(name, command):
    client_id, client_secret = keys(name)
    answer = request_token(client_id, client_secret)
    env = dict(os.environ)
    env[CLIENT_ID] = client_id
    env[CLIENT_SECRET] = client_secret
    env[ACCESS_TOKEN] = answer["access_token"]
    env[TOKEN_URL_VARIABLE] = token_url()
    try:
        os.execvpe(command[0], command, env)
    except OSError as error:
        raise Failed("%s: %s" % (command[0], error.strerror))


def command_list():
    directory = keys_dir()
    try:
        names = sorted(entry[:-len(SUFFIX)] for entry in os.listdir(directory)
                       if entry.endswith(SUFFIX) and NAME.match(entry[:-len(SUFFIX)]))
    except OSError:
        names = []
    if not names:
        print("no key files in %s" % directory)
        return 0
    code = 0
    for name in names:
        try:
            empty = [variable for variable, is_filled in filled(name) if not is_filled]
            print("%s: ok, %s" % (name, "%s empty" % " and ".join(empty) if empty else "filled in"))
        except Refused as refused:
            print("%s: refused" % name)
            report(refused.problems, sys.stdout)
            code = 1
    return code


def command_self_test():
    """init and check in a temporary directory, without the network and the keys of the user."""
    def expect(condition, what):
        if not condition:
            raise Failed("self-test: %s" % what)

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CONFIG_HOME"] = tmp
        path = key_file(DEFAULT)
        with open(os.devnull, "w") as null:
            stdout, sys.stdout = sys.stdout, null
            try:
                command_init(DEFAULT)
            finally:
                sys.stdout = stdout
        expect(stat.S_IMODE(os.lstat(path).st_mode) == FILE_MODE, "init did not create mode 600")
        expect(inspect(DEFAULT) == [], "check refused the file that init created")
        expect(filled(DEFAULT) == [(CLIENT_ID, False), (CLIENT_SECRET, False)],
               "the file that init created is not empty")
        os.chmod(path, 0o644)
        expect(len(inspect(DEFAULT)) == 1, "check accepted a file of mode 644")
        os.chmod(path, FILE_MODE)
        os.chmod(os.path.dirname(path), 0o755)
        expect(len(inspect(DEFAULT)) == 1, "check accepted a directory of mode 755")
    print("self-test passed")
    return 0


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="keys.py", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=__doc__.split("\n\n")[0],
        epilog="The key files are in %s.\nNo command prints the Consumer Secret or an access token."
        % keys_dir())
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.required = True
    for command, text in (("init", "create an empty key file, and print its path"),
                          ("check", "check the permissions of a key file"),
                          ("verify", "check that the keys get an access token")):
        sub = commands.add_parser(command, help=text, description=text)
        sub.add_argument("name", nargs="?", default=DEFAULT,
                         help="the name of the key file (default: %s)" % DEFAULT)
    commands.add_parser("exec", help="run a command with the keys and a fresh access token in "
                        "its environment: exec [name] -- command")
    commands.add_parser("list", help="list the key files, with the result of check for each")
    commands.add_parser("self-test", help="test init and check in a temporary directory")
    if argv[:1] == ["exec"] and "--" in argv:
        # argparse cannot be relied on to leave the options of the command alone.
        split = argv.index("--")
        names, command = argv[1:split], argv[split + 1:]
        if len(names) > 1 or not command or (names and names[0].startswith("-")):
            parser.error("usage: keys.py exec [name] -- command [argument ...]")
        return argparse.Namespace(command="exec", name=names[0] if names else DEFAULT,
                                  run=command)
    if argv[:1] == ["exec"] and not set(argv) & {"-h", "--help"}:
        parser.error("usage: keys.py exec [name] -- command [argument ...]")
    return parser.parse_args(argv)


def main(argv):
    if os.name == "nt":
        sys.stderr.write("keys.py: Windows is not supported, because it has no file modes to "
                         "protect the keys with: use WSL.\n")
        return 1
    args = arguments(argv)
    try:
        if args.command == "init":
            return command_init(args.name)
        if args.command == "check":
            return command_check(args.name)
        if args.command == "verify":
            return command_verify(args.name)
        if args.command == "exec":
            return command_exec(args.name, args.run)
        if args.command == "list":
            return command_list()
        return command_self_test()
    except Refused as refused:
        report(refused.problems)
    except Failed as failed:
        sys.stderr.write("failed:  %s\n" % failed)
    except Exception as error:  # noqa: BLE001
        # Without the message or a traceback, which could contain a key.
        sys.stderr.write("failed:  unexpected error: %s\n" % type(error).__name__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
