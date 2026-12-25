import os
import socket
import struct


def scan_clamd(content):
    host = os.getenv("CLAMAV_HOST")
    if not host:
        raise ValueError("Antivirus indisponible")
    with socket.create_connection(
        (host, int(os.getenv("CLAMAV_PORT", "3310"))), timeout=10
    ) as conn:
        conn.sendall(b"zINSTREAM\0")
        for start in range(0, len(content), 65536):
            block = content[start : start + 65536]
            conn.sendall(struct.pack("!I", len(block)) + block)
        conn.sendall(struct.pack("!I", 0))
        with conn.makefile("rb") as stream:
            result = stream.read(len(b"stream: OK\0"))
        if result != b"stream: OK\0":
            raise ValueError("Analyse antivirus refusée")
