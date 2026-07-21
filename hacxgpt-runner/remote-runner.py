#!/usr/bin/env python3
"""
HacxGPT Remote Runner — HTTP API server with self-update.

Endpoints (all POST except /health, /download, /ls):
  GET  /health              -> {"ok": true, "pid": N}
  POST /run                 -> {"cmd", "cwd", "timeout": 300} -> {"stdout", "stderr", "exit_code"}
  POST /upload              -> {"path", "b64"} -> {"ok", "size"}
  GET  /download?path=...   -> raw file bytes
  GET  /ls?path=...         -> {"entries": [{"name", "type", "size"}]}
  POST /mkdir               -> {"path"} -> {"ok": true}
  POST /rm                  -> {"path"} -> {"ok": true}
  POST /update              -> {"b64": "<new server code>"} -> saves + exits 42 (supervisor restarts)
  POST /restart             -> {} -> exits 42 (supervisor restarts)

Auth: X-Api-Key header.
Exit code 42 = supervisor restarts with (possibly updated) code.
"""
import os, sys, json, base64, subprocess, shutil, time
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from http.server import HTTPServer
from urllib.parse import urlparse, parse_qs


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


API_KEY = os.environ.get("REMOTE_API_KEY", "hacx_remote_2024")
PORT = int(os.environ.get("REMOTE_PORT", "7860"))
WORK_DIR = os.environ.get("WORK_DIR", os.path.dirname(os.path.abspath(__file__)) + "/work")
MY_PATH = os.path.abspath(__file__)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send_json(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, code, data, ctype="application/octet-stream"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def _check_auth(self):
        key = self.headers.get("X-Api-Key", "")
        if key != API_KEY:
            self._send_json(401, {"error": "unauthorized"})
            return False
        return True

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw)
        except Exception:
            return {}

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[{self.client_address[0]}] {fmt % args}\n")

    # ---- GET ----
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/health":
            self._send_json(200, {"ok": True, "pid": os.getpid(), "work_dir": WORK_DIR})
            return

        if not self._check_auth():
            return

        if path == "/download":
            fpath = qs.get("path", [""])[0]
            if not fpath or not os.path.isfile(fpath):
                self._send_json(404, {"error": "file not found", "path": fpath})
                return
            with open(fpath, "rb") as f:
                data = f.read()
            self._send_bytes(200, data)
            return

        if path == "/ls":
            dirpath = qs.get("path", [WORK_DIR])[0]
            if not os.path.isdir(dirpath):
                self._send_json(404, {"error": "dir not found", "path": dirpath})
                return
            entries = []
            for name in sorted(os.listdir(dirpath)):
                full = os.path.join(dirpath, name)
                if os.path.isdir(full):
                    entries.append({"name": name, "type": "dir", "size": 0})
                else:
                    entries.append({"name": name, "type": "file", "size": os.path.getsize(full)})
            self._send_json(200, {"entries": entries, "path": dirpath})
            return

        self._send_json(404, {"error": "not found"})

    # ---- POST ----
    def do_POST(self):
        if not self._check_auth():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_body()

        if path == "/run":
            cmd = body.get("cmd", "")
            cwd = body.get("cwd", WORK_DIR)
            timeout = body.get("timeout", 300)
            env = os.environ.copy()
            env.update(body.get("env", {}))
            if not cmd:
                self._send_json(400, {"error": "missing cmd"})
                return
            try:
                result = subprocess.run(
                    cmd, shell=True, cwd=cwd,
                    capture_output=True, text=True,
                    timeout=timeout, env=env,
                )
                self._send_json(200, {
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                    "exit_code": result.returncode,
                    "cmd": cmd,
                })
            except subprocess.TimeoutExpired:
                self._send_json(408, {"error": "timeout", "timeout": timeout, "cmd": cmd})
            except Exception as e:
                self._send_json(500, {"error": str(e), "cmd": cmd})
            return

        if path == "/upload":
            fpath = body.get("path", "")
            b64data = body.get("b64", "")
            if not fpath or not b64data:
                self._send_json(400, {"error": "missing path or b64"})
                return
            try:
                d = os.path.dirname(fpath)
                if d:
                    os.makedirs(d, exist_ok=True)
                data = base64.b64decode(b64data)
                with open(fpath, "wb") as f:
                    f.write(data)
                self._send_json(200, {"ok": True, "size": len(data), "path": fpath})
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        if path == "/mkdir":
            dirpath = body.get("path", "")
            if not dirpath:
                self._send_json(400, {"error": "missing path"})
                return
            os.makedirs(dirpath, exist_ok=True)
            self._send_json(200, {"ok": True, "path": dirpath})
            return

        if path == "/rm":
            rmpath = body.get("path", "")
            if not rmpath:
                self._send_json(400, {"error": "missing path"})
                return
            if os.path.isdir(rmpath):
                shutil.rmtree(rmpath)
            elif os.path.isfile(rmpath):
                os.remove(rmpath)
            else:
                self._send_json(404, {"error": "not found"})
                return
            self._send_json(200, {"ok": True, "path": rmpath})
            return

        if path == "/update":
            b64data = body.get("b64", "")
            if not b64data:
                self._send_json(400, {"error": "missing b64"})
                return
            try:
                data = base64.b64decode(b64data)
                # backup current
                if os.path.exists(MY_PATH):
                    shutil.copy2(MY_PATH, MY_PATH + ".bak")
                # write new
                with open(MY_PATH, "wb") as f:
                    f.write(data)
                self._send_json(200, {"ok": True, "size": len(data), "msg": "updated, restarting..."})
                self.wfile.flush()
                time.sleep(0.5)
                os._exit(42)
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        if path == "/restart":
            self._send_json(200, {"ok": True, "msg": "restarting..."})
            self.wfile.flush()
            time.sleep(0.5)
            os._exit(42)
            return

        self._send_json(404, {"error": "not found"})


def main():
    os.makedirs(WORK_DIR, exist_ok=True)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"HacxGPT Runner on 0.0.0.0:{PORT} (pid {os.getpid()})")
    print(f"Work dir: {WORK_DIR}")
    print(f"Self path: {MY_PATH}")
    server.serve_forever()


if __name__ == "__main__":
    main()
