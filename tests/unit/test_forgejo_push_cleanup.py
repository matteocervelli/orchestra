from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import HTTPServer
from pathlib import Path
from threading import Thread

import pytest

from orchestra.forgejo_push_cleanup import Handler, Receiver

SECRET = b"synthetic-webhook-key"


def git(path: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(path), *args], text=True, stderr=subprocess.PIPE
    ).strip()


@pytest.fixture
def checkout(
    tmp_path: Path, request: pytest.FixtureRequest
) -> tuple[Receiver, Path, str]:
    repo = tmp_path / "work"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "--allow-empty",
        "-m",
        "fixture",
    )
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "branch", getattr(request, "param", "release/v1"))
    bare = tmp_path / "fixture.git"
    git(tmp_path, "clone", "--bare", str(repo), str(bare))
    calls = tmp_path / "calls"
    trigger = tmp_path / "post-merge.sh"
    trigger.write_text(
        "#!/bin/sh\n"
        'test "$1" = --after-push && test "$2" = forge/fixture || exit 2\n'
        'test "$3" = mirror/fixture || exit 2\n'
        f'actual=$(git ls-remote --heads "{bare}" "$4") || exit 2\n'
        'test "${actual%%[[:space:]]*}" = "$5" || exit 2\n'
        f'printf "%s %s\\n" "$4" "$5" >> "{calls}"\n'
    )
    trigger.chmod(0o700)
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    return (
        Receiver(SECRET, {"forge/fixture": "mirror/fixture"}, trigger, receipts),
        calls,
        sha,
    )


def delivery(ref: str, sha: str, repo: str = "forge/fixture") -> tuple[bytes, str]:
    body = json.dumps({"ref": ref, "after": sha, "repository": {"full_name": repo}})
    raw = body.encode()
    return raw, hmac.new(SECRET, raw, hashlib.sha256).hexdigest()


@pytest.fixture
def endpoint(checkout: tuple[Receiver, Path, str]) -> Iterator[int]:
    class FixtureHandler(Handler):
        receiver = checkout[0]

    with HTTPServer(("127.0.0.1", 0), FixtureHandler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield int(server.server_port)
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("checkout", ["release", "release/v1"], indirect=True)
def test_http_push_to_trigger_once_for_main_and_release(
    checkout: tuple[Receiver, Path, str], endpoint: int
) -> None:
    receiver, calls, sha = checkout
    refs = git(
        calls.parent / "fixture.git", "for-each-ref", "--format=%(refname)"
    ).splitlines()
    assert len(refs) == 2
    for ref in refs:
        body, signature = delivery(ref, sha)
        headers = {
            "Content-Type": "application/json",
            "X-Forgejo-Event": "push",
            "X-Forgejo-Signature": signature,
        }
        for expected in [202, 200]:
            conn = HTTPConnection("127.0.0.1", endpoint, timeout=5)
            conn.request("POST", "/forgejo/push-cleanup", body, headers)
            with conn.getresponse() as response:
                assert response.status == expected
                assert json.load(response)["status"] == (
                    "accodato" if expected == 202 else "saltato_duplicato"
                )
            conn.close()
    assert calls.read_text().splitlines() == [f"{ref} {sha}" for ref in refs]
    assert len(list(receiver.receipts.iterdir())) == len(refs)


@pytest.mark.parametrize(
    ("event", "ref", "repo", "deleted", "signed", "expected"),
    [
        ("push", "refs/heads/feature/unsafe", "forge/fixture", False, True, 200),
        ("push", "refs/tags/release/v1", "forge/fixture", False, True, 200),
        ("push", "refs/heads/release/../other", "forge/fixture", False, True, 200),
        ("push", "refs/heads/main", "forge/unlisted", False, True, 200),
        ("push", "refs/heads/main", "forge/fixture", True, True, 200),
        ("pull_request", "refs/heads/main", "forge/fixture", False, True, 200),
        ("push", "refs/heads/main", "forge/fixture", False, False, 403),
    ],
)
def test_ineligible_events_never_invoke_trigger(
    checkout: tuple[Receiver, Path, str],
    event: str,
    ref: str,
    repo: str,
    deleted: bool,
    signed: bool,
    expected: int,
) -> None:
    receiver, calls, sha = checkout
    body, signature = delivery(ref, "0" * 40 if deleted else sha, repo)
    code, status = receiver.receive(event, signature if signed else "", body)
    assert (code, status) == (
        expected,
        "saltato" if signed else "firma_non_valida",
    )
    assert not calls.exists()
    assert list(receiver.receipts.iterdir()) == []


def test_trigger_failure_is_distinct_from_skip_and_needs_reconciliation(
    checkout: tuple[Receiver, Path, str],
) -> None:
    receiver, calls, _ = checkout
    body, signature = delivery("refs/heads/main", "a" * 40)
    assert receiver.receive("push", signature, body) == (503, "errore")
    assert receiver.receive("push", signature, body) == (503, "da_riconciliare")
    receipt = next(receiver.receipts.iterdir())
    assert [json.loads(row)["status"] for row in receipt.read_text().splitlines()] == [
        "invio",
        "errore",
    ]
    assert not calls.exists()


def test_concurrent_retries_invoke_trigger_once(
    checkout: tuple[Receiver, Path, str],
) -> None:
    receiver, calls, sha = checkout
    body, signature = delivery("refs/heads/main", sha)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [
            pool.submit(receiver.receive, "push", signature, body) for _ in range(2)
        ]
        assert sorted(result.result()[0] for result in results) == [200, 202]
    assert calls.read_text().splitlines() == [f"refs/heads/main {sha}"]


@pytest.mark.skipif(
    shutil.which("systemd-analyze") is None, reason="systemd-analyze unavailable"
)
def test_systemd_service_verifies(tmp_path: Path) -> None:
    template = (
        Path(__file__).resolve().parents[2]
        / "deploy/systemd/orchestra-forgejo-push-cleanup.service.in"
    ).read_text()
    service = tmp_path / "orchestra-forgejo-push-cleanup.service"
    service.write_text(
        template.replace("@FORGEJO_SIGNATURE_FILE@", str(tmp_path / "secret"))
        .replace("@ORCHESTRA_SOURCE@", str(tmp_path / "source"))
        .replace("@REPOSITORY_MAP@", str(tmp_path / "repos.json"))
        .replace("@ORCHESTRA_TRIGGER@", str(tmp_path / "trigger"))
        .replace("@LISTEN_PORT@", "8766")
    )
    result = subprocess.run(
        ["systemd-analyze", "verify", "--man=no", str(service)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
