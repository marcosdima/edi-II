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
from dotenv import find_dotenv, load_dotenv

from .config import get_ngrok_domains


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
            cleaned = line.removeprefix("ERROR:").strip()
            if not cleaned:
                return "", "", ""
            lower = cleaned.lower()
            if "err_ngrok" in lower or "error" in lower or "failed" in lower:
                return "", " ".join(cleaned.split()), "text_error"
            return "", "", ""

        if not isinstance(data, dict):
            return "", "", ""

        lvl = str(data.get("lvl") or "").lower()
        msg = " ".join(str(data.get("msg") or "").split())
        err = " ".join(str(data.get("err") or "").split())
        url = str(data.get("url") or "")

        if url.startswith("https://"):
            return url, "", lvl
        if err or lvl in ("eror", "error", "crit") or "failed" in msg.lower():
            if err == "reconnecting session closed":
                return "", "", lvl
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

    def cleanup_orphans(self) -> list[int]:
        """Terminate any stray ngrok agents left over from previous runs.

        Returns any managed PIDs that could not be terminated (e.g. due to permissions).
        """
        pids = self._find_managed_pids()
        if not pids:
            return []
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        time.sleep(0.1)
        remaining = self._find_managed_pids()
        for pid in remaining:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        return self._find_managed_pids()

    def start(self, target_url: str, timeout: float = 12.0) -> tuple[bool, str, str]:
        """Start ngrok pointing at target_url and wait for its public HTTPS URL."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._public_url:
                return True, self._public_url, "Túnel ngrok ya activo."

        ngrok_bin = self.find_binary()
        if not ngrok_bin:
            return False, "", "No se encontró 'ngrok' instalado en el sistema."

        self.stop()
        remaining_pids = self.cleanup_orphans()
        existing_api_url = _extract_ngrok_url_from_api(timeout=0.3)
        if existing_api_url:
            pids_text = ", ".join(str(pid) for pid in remaining_pids)
            if pids_text:
                return (
                    False,
                    "",
                    f"Ya hay otro proceso ngrok activo ({existing_api_url}, PID {pids_text}) "
                    "y no se pudo cerrar automáticamente por permisos del sistema (snap/AppArmor). "
                    f"Cerralo desde una terminal del sistema con: kill {pids_text}",
                )
            return (
                False,
                "",
                f"Ya hay otro túnel ngrok activo en 127.0.0.1:4040 ({existing_api_url}). "
                "Cerralo antes de abrir uno nuevo.",
            )

        load_dotenv(find_dotenv(usecwd=True), override=False)
        domains = get_ngrok_domains()
        candidates = domains if domains else [""]

        last_detail = ""
        for domain in candidates:
            ok, pub_url, detail = self._start_with_domain(
                ngrok_bin, target_url, domain, timeout=timeout
            )
            if ok:
                return True, pub_url, detail
            last_detail = detail
            lower = detail.lower()
            if "err_ngrok_320" not in lower and "reserved for another account" not in lower:
                return False, "", detail
        return False, "", last_detail

    def _start_with_domain(
        self,
        ngrok_bin: str,
        target_url: str,
        static_domain: str,
        *,
        timeout: float,
    ) -> tuple[bool, str, str]:
        """Spawn ngrok once with an optional --url domain and wait for readiness."""
        cmd = [ngrok_bin, "http", target_url, "--log=stdout", "--log-format=json"]
        expected_host = (
            static_domain.removeprefix("https://").removeprefix("http://").split("/", 1)[0].lower()
            if static_domain
            else ""
        )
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
                    pub_url, err_detail, err_lvl = self._parse_log_line(item)
                    if pub_url:
                        with self._lock:
                            self._public_url = pub_url
                        return True, pub_url, "Túnel ngrok activo."
                    if err_detail and (err_lvl != "text_error" or not last_error):
                        last_error = err_detail
            except queue.Empty:
                pass

            api_url = _extract_ngrok_url_from_api(timeout=0.5)
            if (
                api_url
                and proc.poll() is None
                and (not expected_host or expected_host in api_url.lower())
            ):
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
