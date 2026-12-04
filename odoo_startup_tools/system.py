"""Thin wrappers around the external commands (git, docker)."""
import subprocess
from contextlib import contextmanager
from fcntl import LOCK_EX, LOCK_NB, flock


class Error(Exception):
    """An expected failure, shown to the user without traceback."""


def run(args, check=True, stdin=None, stdout=None, timeout=None):
    """Run a command; return the completed process with text output.

    When ``stdout`` is a file, both output streams are written to it.
    """
    args = [str(a) for a in args]
    try:
        done = subprocess.run(
            args,
            stdin=stdin if stdin is not None else subprocess.DEVNULL,
            stdout=stdout or subprocess.PIPE,
            stderr=subprocess.STDOUT if stdout else subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise Error("timeout after %s s: %s" % (timeout, " ".join(args))) from exc
    done.out = (done.stdout or b"").decode(errors="replace")
    if check and done.returncode:
        detail = (done.stderr or b"").decode(errors="replace") or done.out
        raise Error("command failed: %s\n%s" % (" ".join(args), detail[-3000:]))
    return done


@contextmanager
def locked(path):
    """Only one operation at a time on a working directory."""
    with open(path, "w") as handle:
        try:
            flock(handle, LOCK_EX | LOCK_NB)
        except BlockingIOError as exc:
            raise Error("another operation is running (%s)" % path) from exc
        yield
