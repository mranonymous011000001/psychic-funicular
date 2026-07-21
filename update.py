#!/usr/bin/env python3
"""
HacxGPT Runner Updater — pushes new server code to a running runner.

Usage:
  python update.py <URL> [API_KEY]

  URL       — the ngrok URL (e.g., https://abc-123.ngrok-free.dev)
  API_KEY   — API key (default: hacx_remote_2024)

What it does:
  1. Reads remote-runner.py from this folder.
  2. Uploads it to the running runner via /update endpoint.
  3. The runner saves the new code, backs up the old, and restarts.
  4. Verifies the runner came back up.

Also supports pushing arbitrary files:
  python update.py <URL> --upload <local_path> <remote_path> [API_KEY]
  python update.py <URL> --run "cmd" [API_KEY]
"""
import sys, os, base64, time, requests

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_KEY = "hacx_remote_2024"


def update_server(url, api_key):
    """Push new remote-runner.py to the runner."""
    server_path = os.path.join(SCRIPT_DIR, "remote-runner.py")
    if not os.path.isfile(server_path):
        print(f"ERROR: {server_path} not found")
        return False

    with open(server_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()

    print(f"Uploading {len(b64)} bytes of new server code...")
    try:
        r = requests.post(
            f"{url}/update",
            headers={"X-Api-Key": api_key, "Content-Type": "application/json"},
            json={"b64": b64},
            timeout=30,
        )
        data = r.json()
        print(f"Response: {r.status_code} {data}")
    except Exception as e:
        print(f"Upload failed: {e}")
        return False

    print("Waiting for restart...")
    for i in range(15):
        time.sleep(2)
        try:
            r = requests.get(f"{url}/health", timeout=5)
            if r.status_code == 200:
                print(f"Runner is back up! {r.json()}")
                return True
        except Exception:
            pass
        print(f"  retry {i+1}/15...")

    print("ERROR: Runner did not come back up!")
    return False


def upload_file(url, api_key, local_path, remote_path):
    """Upload an arbitrary file."""
    if not os.path.isfile(local_path):
        print(f"ERROR: {local_path} not found")
        return False
    with open(local_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    r = requests.post(
        f"{url}/upload",
        headers={"X-Api-Key": api_key, "Content-Type": "application/json"},
        json={"path": remote_path, "b64": b64},
        timeout=120,
    )
    print(f"Upload: {r.status_code} {r.json()}")
    return r.status_code == 200


def run_cmd(url, api_key, cmd, timeout=300):
    """Run a command on the runner."""
    r = requests.post(
        f"{url}/run",
        headers={"X-Api-Key": api_key, "Content-Type": "application/json"},
        json={"cmd": cmd, "timeout": timeout},
        timeout=timeout + 30,
    )
    data = r.json()
    print(data.get("stdout", ""))
    if data.get("stderr"):
        print("STDERR:", data["stderr"][:2000])
    print(f"[exit {data.get('exit_code', '?')}]")
    return data.get("exit_code", 1) == 0


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    url = sys.argv[1].rstrip("/")

    if "--upload" in sys.argv:
        idx = sys.argv.index("--upload")
        local = sys.argv[idx + 1]
        remote = sys.argv[idx + 2]
        key = sys.argv[idx + 3] if len(sys.argv) > idx + 3 else DEFAULT_KEY
        ok = upload_file(url, key, local, remote)
        sys.exit(0 if ok else 1)

    if "--run" in sys.argv:
        idx = sys.argv.index("--run")
        cmd = sys.argv[idx + 1]
        key = sys.argv[idx + 2] if len(sys.argv) > idx + 2 else DEFAULT_KEY
        ok = run_cmd(url, key, cmd)
        sys.exit(0 if ok else 1)

    key = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_KEY
    ok = update_server(url, key)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
