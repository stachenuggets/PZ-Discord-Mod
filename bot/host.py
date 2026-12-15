"""Talks to the game host: reads the raid log and drives the panel. All calls block."""
import ftplib
import json
import os
import urllib.error
import urllib.request

import paramiko

HERE = os.path.dirname(os.path.abspath(__file__))


class LogReader:
    def __init__(self, cfg):
        self.kind = cfg.get("type", "sftp").strip().lower()
        if self.kind not in ("sftp", "ftp", "local"):
            raise SystemExit("config.ini: [log] type must be sftp, ftp or local")
        self.cfg, self.path = cfg, cfg["path"].strip()
        self.conn = self.ssh = None

    def _connect(self):
        c = self.cfg
        host, port = c["host"].strip(), c.getint("port")
        if self.kind == "sftp":
            self.ssh = paramiko.SSHClient()
            keys = os.path.join(HERE, "known_hosts")
            open(keys, "a").close()
            self.ssh.load_host_keys(keys)
            # Remembers the key on first connect; refuses if it changes later.
            self.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            self.ssh.connect(host, port, c["username"], c["password"], timeout=15,
                             look_for_keys=False, allow_agent=False)
            self.conn = self.ssh.open_sftp()
            self.conn.get_channel().settimeout(20)
        else:
            self.conn = ftplib.FTP(timeout=20)
            self.conn.connect(host, port)
            self.conn.login(c["username"], c["password"])
            self.conn.voidcmd("TYPE I")

    def close(self):
        for c in (self.conn, self.ssh):
            try:
                if c:
                    c.close()
            except Exception:
                pass
        self.conn = self.ssh = None

    def _read(self, pos):
        """(file size, bytes from pos on). pos None reads nothing."""
        if self.kind == "local":
            size = os.path.getsize(self.path)
            if pos is None or size == pos:
                return size, b""
            with open(self.path, "rb") as f:
                f.seek(pos if pos <= size else 0)
                return size, f.read()
        if not self.conn:
            self._connect()
        if self.kind == "sftp":
            size = self.conn.stat(self.path).st_size
            if pos is None or size == pos:
                return size, b""
            with self.conn.open(self.path, "rb") as f:
                f.seek(pos if pos <= size else 0)
                return size, f.read()
        size = self.conn.size(self.path)
        if pos is None or size == pos:
            return size, b""
        chunks = []
        self.conn.retrbinary("RETR " + self.path, chunks.append, rest=pos if pos <= size else 0)
        return size, b"".join(chunks)

    def poll(self, pos):
        """(new position, complete new lines). pos None means start at the end."""
        try:
            size, data = self._read(pos)
        except (FileNotFoundError, ftplib.error_perm) as err:
            if isinstance(err, ftplib.error_perm) and not str(err).startswith("550"):
                self.close()
                raise
            return 0, []  # the mod creates the file on the first logged shot
        except Exception:
            self.close()
            raise
        if pos is None:
            return size, []
        start = pos if pos <= size else 0  # shrank: file was cleared
        end = data.rfind(b"\n") + 1        # leave a half-written line for next time
        return start + end, data[:end].decode("utf-8", "replace").split("\n")[:-1]


class PanelError(Exception):
    pass


class Panel:
    def __init__(self, cfg):
        self.url = cfg.get("url", "").strip().rstrip("/")
        self.key = cfg.get("api_key", "").strip()
        self.server = cfg.get("server_id", "").strip()
        self.ready = bool(self.url and self.key and self.server)

    def _call(self, path, body=None):
        req = urllib.request.Request(
            f"{self.url}/api/client/servers/{self.server}/{path}",
            None if body is None else json.dumps(body).encode(),
            {"Authorization": f"Bearer {self.key}", "Accept": "application/json",
             "Content-Type": "application/json", "User-Agent": "ZomboidWarBot/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                raw = res.read()
            return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            raise PanelError(f"panel returned HTTP {err.code}") from None
        except (OSError, ValueError) as err:
            raise PanelError(f"couldn't reach the panel ({type(err).__name__})") from None

    def power(self, signal):
        self._call("power", {"signal": signal})

    def command(self, text):
        self._call("command", {"command": text})

    def status(self):
        try:
            return self._call("resources")["attributes"]["current_state"]
        except (KeyError, TypeError):
            raise PanelError("unexpected reply from the panel") from None
