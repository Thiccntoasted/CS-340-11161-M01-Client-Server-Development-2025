"""Start an isolated MongoDB instance with authentication enabled.

This runs a second mongod on its own port with its own data directory, so the
least-privilege setup can be demonstrated end to end without changing the
machine's main MongoDB service or affecting any other database on it.

The data directory is gitignored. Stopping the process and deleting the folder
undoes everything this script does.

Usage:
    python -m tools.secure_mongod --start      # first run: starts without auth
    python -m tools.secure_mongod --status
    python -m tools.secure_mongod --stop

The first start deliberately runs without --auth so the users can be created;
restart with --auth once provisioning is done. `--secure` does both in order.
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time

DEFAULT_PORT = 27018
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        ".mongo-data")
LOG_PATH = os.path.join(DATA_DIR, "mongod.log")
PID_PATH = os.path.join(DATA_DIR, "mongod.pid")

SEARCH_GLOBS = [
    r"C:\Program Files\MongoDB\Server\*\bin\mongod.exe",
    r"C:\Program Files (x86)\MongoDB\Server\*\bin\mongod.exe",
]


def find_mongod():
    """Locate mongod, preferring PATH and falling back to the usual install spots."""
    found = shutil.which("mongod")
    if found:
        return found

    import glob
    candidates = []
    for pattern in SEARCH_GLOBS:
        candidates.extend(glob.glob(pattern))
    if candidates:
        # Highest version number last after a natural-ish sort.
        return sorted(candidates)[-1]
    return None


def port_open(port, host="127.0.0.1", timeout=0.5):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def wait_for_port(port, seconds=25):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if port_open(port):
            return True
        time.sleep(0.4)
    return False


def read_pid():
    if not os.path.exists(PID_PATH):
        return None
    try:
        with open(PID_PATH, encoding="utf-8") as handle:
            return int(handle.read().strip())
    except (ValueError, OSError):
        return None


def start(port, auth):
    mongod = find_mongod()
    if not mongod:
        print("Could not find mongod.exe. Install MongoDB Server or put mongod on "
              "PATH.", file=sys.stderr)
        return 1

    if port_open(port):
        print("Port %d is already serving. Use --stop first if you want a restart."
              % port)
        return 0

    os.makedirs(DATA_DIR, exist_ok=True)

    command = [mongod, "--port", str(port), "--dbpath", DATA_DIR,
               "--logpath", LOG_PATH, "--logappend", "--bind_ip", "127.0.0.1"]
    if auth:
        command.append("--auth")

    print("Starting %s" % mongod)
    print("  port    %d" % port)
    print("  dbpath  %s" % DATA_DIR)
    print("  auth    %s" % ("ENABLED" if auth else "disabled (provisioning mode)"))

    creation_flags = 0
    if os.name == "nt":
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS

    process = subprocess.Popen(command, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=creation_flags)
    with open(PID_PATH, "w", encoding="utf-8") as handle:
        handle.write(str(process.pid))

    if not wait_for_port(port):
        print("mongod did not start listening. Check %s" % LOG_PATH, file=sys.stderr)
        return 1

    print("Listening on 127.0.0.1:%d (pid %d)" % (port, process.pid))
    return 0


def stop(port):
    pid = read_pid()
    if pid is None and not port_open(port):
        print("Nothing running.")
        return 0

    if pid is not None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=False)
        else:
            import signal
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    deadline = time.time() + 15
    while time.time() < deadline and port_open(port):
        time.sleep(0.4)

    if os.path.exists(PID_PATH):
        os.remove(PID_PATH)

    print("Stopped." if not port_open(port) else "Port %d still open." % port)
    return 0


def status(port):
    pid = read_pid()
    listening = port_open(port)
    print("port %d   %s" % (port, "listening" if listening else "closed"))
    print("pid file %s" % (pid if pid else "(none)"))
    print("dbpath   %s%s" % (DATA_DIR, "" if os.path.isdir(DATA_DIR) else " (missing)"))
    print("log      %s" % LOG_PATH)
    return 0 if listening else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--start", action="store_true",
                       help="start without auth, so users can be created")
    group.add_argument("--start-auth", action="store_true",
                       help="start with authentication enforced")
    group.add_argument("--stop", action="store_true")
    group.add_argument("--status", action="store_true")
    args = parser.parse_args(argv)

    if args.stop:
        return stop(args.port)
    if args.status:
        return status(args.port)
    return start(args.port, auth=args.start_auth)


if __name__ == "__main__":
    sys.exit(main())
