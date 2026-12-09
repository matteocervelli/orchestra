"""Receive signed Forgejo push events and invoke the existing cleanup trigger."""

from __future__ import annotations

import argparse
import fcntl
import hmac
import json
import os
import re
import subprocess
from collections.abc import Mapping
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
REF = re.compile(r"refs/heads/(?:main|release(?:/[^\s]+)?)")
SHA = re.compile(r"[0-9a-f]{40}")
MAX_BODY = 2 * 1024 * 1024
Result = tuple[int, str]
Delivery = tuple[str, str, str]


def signed(secret: bytes, signature: str, body: bytes) -> bool:
    return (
        len(signature) == 64
        and signature.isascii()
        and hmac.compare_digest(signature, hmac.digest(secret, body, "sha256").hex())
    )


def parse_delivery(body: bytes) -> Delivery | None:
    try:
        payload = json.loads(body)
        values = (
            payload["repository"]["full_name"],
            payload["ref"],
            payload["after"],
        )
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return values if all(isinstance(value, str) for value in values) else None


class Receiver:
    def __init__(
        self, secret: bytes, repos: Mapping[str, str], trigger: Path, receipts: Path
    ) -> None:
        self.secret = secret
        self.repos = repos
        self.trigger = trigger
        self.receipts = receipts

    def receive(self, event: str, signature: str, body: bytes) -> Result:
        if not signed(self.secret, signature, body):
            return 403, "firma_non_valida"
        if event != "push":
            return 200, "saltato"
        delivery = parse_delivery(body)
        if delivery is None:
            return 400, "payload_non_valido"
        repo, ref, sha = delivery
        if repo not in self.repos or not REF.fullmatch(ref) or sha == "0" * 40:
            return 200, "saltato"
        if not SHA.fullmatch(sha):
            return 400, "sha_non_valido"
        try:
            check = subprocess.run(
                ["git", "check-ref-format", ref],  # nosec B603 B607
                check=False,
                timeout=5,
            )
            if check.returncode:
                return 200, "saltato"
            return self.dispatch(repo, ref, sha)
        except (OSError, subprocess.TimeoutExpired):
            return 503, "errore"

    def dispatch(self, repo: str, ref: str, sha: str) -> Result:
        identity = {"repo": repo, "ref": ref, "sha": sha}
        key = sha256(json.dumps(identity).encode()).hexdigest()
        with (self.receipts / key).open("a+", encoding="utf-8") as receipt:
            fcntl.flock(receipt, fcntl.LOCK_EX)
            receipt.seek(0)
            last = None
            for line in receipt:
                try:
                    last = json.loads(line)["status"]
                except (ValueError, KeyError, TypeError):
                    return 503, "ricevuta_illeggibile"
            if last == "accodato":
                return 200, "saltato_duplicato"
            if last is not None:
                return 503, "da_riconciliare"

            def record(status: str) -> None:
                receipt.write(json.dumps({**identity, "status": status}) + "\n")
                receipt.flush()
                os.fsync(receipt.fileno())

            record("invio")
            directory = os.open(self.receipts, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            try:
                result = subprocess.run(
                    [
                        str(self.trigger),
                        "--after-push",
                        repo,
                        self.repos[repo],
                        ref,
                        sha,
                    ],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=90,
                )  # nosec B603
            except (OSError, subprocess.TimeoutExpired):
                record("errore")
                return 503, "errore"
            if result.returncode:
                record("errore")
                return 503, "errore"
            record("accodato")
            return 202, "accodato"


class Handler(BaseHTTPRequestHandler):
    receiver: ClassVar[Receiver]

    def setup(self) -> None:
        self.request.settimeout(10)
        super().setup()

    def do_POST(self) -> None:
        if self.path != "/forgejo/push-cleanup":
            self.reply((404, "ingresso_sconosciuto"))
            return
        lengths = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get("Transfer-Encoding") is not None
            or len(lengths) != 1
            or not re.fullmatch(r"[0-9]{1,9}", lengths[0])
            or not 0 < int(lengths[0]) <= MAX_BODY
        ):
            self.reply((400, "lunghezza_non_valida"))
            return
        if self.headers.get_content_type() != "application/json":
            self.reply((415, "formato_non_valido"))
            return
        try:
            body = self.rfile.read(int(lengths[0]))
        except TimeoutError:
            self.reply((408, "timeout"))
            return
        if len(body) != int(lengths[0]):
            self.reply((400, "payload_incompleto"))
            return
        self.reply(
            self.receiver.receive(
                self.headers.get("X-Forgejo-Event", ""),
                self.headers.get("X-Forgejo-Signature", ""),
                body,
            )
        )

    def reply(self, result: Result) -> None:
        code, status = result
        data = (json.dumps({"status": status}) + "\n").encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, _format: str, *args: object) -> None:
        # The sender controls the request URL. Keep payloads and URLs out of logs.
        return


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repos", type=Path, required=True)
    parser.add_argument("--secret-file", type=Path, required=True)
    parser.add_argument("--trigger", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    secret = args.secret_file.read_bytes().strip()
    repos = json.loads(args.repos.read_text(encoding="utf-8"))
    if not secret or not isinstance(repos, dict) or not repos:
        parser.error("configurazione Forgejo incompleta")
    if not all(
        REPOSITORY.fullmatch(source)
        and isinstance(target, str)
        and REPOSITORY.fullmatch(target)
        for source, target in repos.items()
    ):
        parser.error("mappa Forgejo → GitHub non valida")
    if len(set(repos.values())) != len(repos):
        parser.error("la mappa deve essere uno a uno")
    if not args.trigger.is_absolute():
        parser.error("percorso assoluto richiesto per il trigger")
    args.receipts.mkdir(mode=0o700, parents=True, exist_ok=True)
    Handler.receiver = Receiver(secret, repos, args.trigger, args.receipts)
    with HTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
