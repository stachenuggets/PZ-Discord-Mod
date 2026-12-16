"""Reads the raid log and talks to the game server console. All calls block."""
import ftplib
import os
import socket
import struct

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


class RconError(Exception):
    pass


class Rcon:
    """Minimal Source-style RCON client, which is what Project Zomboid uses. One short connection per command."""

    def __init__(self, cfg):
        self.host = cfg.get("host", "").strip()
        self.port = cfg.getint("port", 27015)
        self.password = cfg.get("password", "")
        self.ready = bool(self.host and self.password)

    @staticmethod
    def _send(sock, req_id, kind, body):
        data = struct.pack("<ii", req_id, kind) + body.encode("utf-8") + b"\x00\x00"
        sock.sendall(struct.pack("<i", len(data)) + data)

    @staticmethod
    def _recv(sock):
        def exact(n):
            buf = b""
            while len(buf) < n:
                chunk = sock.recv(n - len(buf))
                if not chunk:
                    raise ConnectionError("closed")
                buf += chunk
            return buf
        size = struct.unpack("<i", exact(4))[0]
        if not 10 <= size <= 8192:
            raise ValueError("bad packet size")
        data = exact(size)
        req_id, kind = struct.unpack("<ii", data[:8])
        return req_id, kind, data[8:-2].decode("utf-8", "replace")

    def command(self, text):
        """Run one console command. Returns the server's reply text."""
        try:
            with socket.create_connection((self.host, self.port), timeout=10) as sock:
                sock.settimeout(10)
                self._send(sock, 1, 3, self.password)
                while True:  # some servers send an empty reply before the auth result
                    req_id, kind, _ = self._recv(sock)
                    if kind == 2:
                        break
                if req_id == -1:
                    raise RconError("RCON password was rejected")
                self._send(sock, 2, 2, text)
                return self._recv(sock)[2]
        except RconError:
            raise
        except (OSError, ValueError, struct.error) as err:
            raise RconError(f"couldn't reach RCON ({type(err).__name__})") from None
