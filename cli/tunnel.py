"""Ngrok tunnel lifecycle manager for exposing the local HTTPS reverse proxy."""

import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

import requests


def _extract_ngrok_url_from_api(timeout: float = 1.0) -> str:
    """Query ngrok's local inspection API for an active HTTPS public URL."""
    try:
        res = requests.get("http://127.0.0.1:4040/api/tunnels", timeout=timeout)
    except requests.RequestException:
        return ""
    if res.status_code != 200:
        return ""
    try:
        payload = res.json()
    except ValueError:
        return ""
    tunnels = payload.get("tunnels", [])
    if not isinstance(tunnels, list):
        return ""
    for tunnel in tunnels:
        if not isinstance(tunnel, dict):
            continue
        pub_url = str(tunnel.get("public_url") or "")
        if pub_url.startswith("https://"):
            return pub_url
    for tunnel in tunnels:
        if isinstance(tunnel, dict) and tunnel.get("public_url"):
            return str(tunnel["public_url"])
    return ""


class NgrokTunnelManager:
    """Manages an ngrok subprocess publishing the local HTTPS proxy to the internet."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._public_url: str = ""

    @property
    def is_running(self) -> bool:
        """Return True when an ngrok subprocess is currently alive."""
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    @property
    def public_url(self) -> str:
        """Return the active public tunnel URL, or empty string if inactive."""
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                return ""
            return self._public_url

    @staticmethod
    def find_binary() -> str | None:
        """Locate the ngrok executable in PATH or common user install directories."""
        found = shutil.which("ngrok")
        if found:
            return found
        home = Path.home()
        for candidate in (
            home / ".local" / "bin" / "ngrok",
            Path("/snap/bin/ngrok"),
            Path("/usr/local/bin/ngrok"),
        ):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        return None

    @staticmethod
    def is_local_port_open(host: str, port: int, timeout: float = 1.0) -> bool:
        """Check whether the local reverse proxy port is accepting TCP connections."""
        target_host = "127.0.0.1" if host in ("localhost", "::1") else host
        try:
            with socket.create_connection((target_host, port), timeout=timeout):
                return True
        except OSError:
            return False

    @staticmethod
    def _parse_log_line(raw_line: str) -> tuple[str, str, str]:
        """Parse an ngrok JSON log line into (public_url, error_detail, level)."""
        line = raw_line.strip()
        if not line:
            return "", "", ""
        try:
            data = json.loads(line)
        except ValueError:
            lower = line.lower()
            if "err_ngrok" in lower or "error" in lower or "failed" in lower:
                return "", line, "error"
            return "", "", ""

        if not isinstance(data, dict):
            return "", "", ""

        lvl = str(data.get("lvl") or "").lower()
        msg = str(data.get("msg") or "")
        err = str(data.get("err") or "")
        url = str(data.get("url") or "")

        if url.startswith("https://"):
            return url, "", lvl
        if err or lvl in ("eror", "error", "crit") or "failed" in msg.lower():
            detail = f"{msg}: {err}".strip(": ") if err else msg
            return "", detail or line, "error"
        return "", "", lvl

    @staticmethod
    def _find_managed_pids() -> list[int]:
        """Return PIDs of running ngrok agents started with our JSON-log signature."""
        proc_dir = Path("/proc")
        if not proc_dir.is_dir():
            return []
        pids: list[int] = []
        my_pid = os.getpid()
        for entry in proc_dir.iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid <= 1 or pid == my_pid:
                continue
            try:
                raw_cmd = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            cmd = raw_cmd.replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if "ngrok" in cmd and "http" in cmd and "--log-format=json" in cmd:
                pids.append(pid)
        return pids

    def cleanup_orphans(self) -> None:
        """Terminate any stray ngrok agents left over from previous runs."""
        for pid in self._find_managed_pids():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        time.sleep(0.1)
        for pid in self._find_managed_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def start(self, target_url: str, timeout: float = 12.0) -> tuple[bool, str, str]:
        """Start ngrok pointing at target_url and wait for its public HTTPS URL."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._public_url:
                return True, self._public_url, "Túnel ngrok ya activo."

        ngrok_bin = self.find_binary()
        if not ngrok_bin:
            return False, "", "No se encontró 'ngrok' instalado en el sistema."

        self.stop()
        self.cleanup_orphans()

        cmd = [ngrok_bin, "http", target_url, "--log=stdout", "--log-format=json"]
        static_domain = os.getenv("NGROK_DOMAIN", "").strip()
        if static_domain:
            cmd.extend(["--url", static_domain])

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=os.environ.copy(),
                start_new_session=True,
            )
        except OSError as err:
            return False, "", f"No se pudo ejecutar ngrok: {err}"

        with self._lock:
            self._proc = proc
            self._public_url = ""

        line_queue: queue.Queue[str | None] = queue.Queue()

        def _reader() -> None:
            if proc.stdout is None:
                line_queue.put(None)
                return
            try:
                for line in proc.stdout:
                    line_queue.put(line)
            finally:
                line_queue.put(None)

        threading.Thread(target=_reader, daemon=True).start()

        deadline = time.monotonic() + timeout
        last_error = ""
        eof_seen = False

        while time.monotonic() < deadline:
            with self._lock:
                if self._proc is not proc:
                    return False, "", "Túnel cancelado."

            remaining = max(0.05, min(0.35, deadline - time.monotonic()))
            try:
                item = line_queue.get(timeout=remaining)
                if item is None:
                    eof_seen = True
                else:
                    pub_url, err_detail, _ = self._parse_log_line(item)
                    if pub_url:
                        with self._lock:
                            self._public_url = pub_url
                        return True, pub_url, "Túnel ngrok activo."
                    if err_detail:
                        last_error = err_detail
            except queue.Empty:
                pass

            api_url = _extract_ngrok_url_from_api(timeout=0.5)
            if api_url and proc.poll() is None:
                with self._lock:
                    self._public_url = api_url
                return True, api_url, "Túnel ngrok activo."

            rc = proc.poll()
            if rc is not None and eof_seen:
                self.stop()
                detail = last_error or f"ngrok finalizó con código {rc}."
                return False, "", detail

        self.stop()
        return (
            False,
            "",
            last_error or "Tiempo de espera agotado esperando la URL pública de ngrok.",
        )

    def stop(self) -> None:
        """Stop the active ngrok subprocess cleanly."""
        with self._lock:
            proc = self._proc
            self._proc = None
            self._public_url = ""

        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.5)
            except OSError:
                pass
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
