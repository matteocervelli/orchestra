"""Private no-replace capture commit; directory discovery never proves success."""

from __future__ import annotations

import json
import os
import stat
import uuid
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .capture_projection import MAX_BYTES, ProjectionError, gap, project_record


@dataclass(frozen=True)
class CaptureRequest:
    directory: Path
    nonce: str

    def __post_init__(self) -> None:
        project_record("RequestNonce", {"nonce": self.nonce})
        if not self.directory.is_absolute() or ".." in self.directory.parts:
            raise ProjectionError("path", "$request")


@dataclass(frozen=True)
class CommittedReceipt:
    nonce: str
    final_name: str
    capsule_digest: str
    final_board_digest: str
    final_generated: str
    byte_count: int
    device: int
    inode: int
    schema: str = "capture-commit/1"
    state: str = "COMMITTED"


@dataclass(frozen=True)
class CaptureOutcome:
    state: str
    nonce: str
    receipt: CommittedReceipt | None = None
    diagnostics: tuple[dict[str, Any], ...] = ()


def _private(fd: int, *, directory: bool) -> os.stat_result:
    info = os.fstat(fd)
    expected = 0o700 if directory else 0o600
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not kind(info.st_mode)
        or stat.S_IMODE(info.st_mode) != expected
        or info.st_uid != os.getuid()
    ):
        raise ProjectionError("permissions", "$storage")
    return info


def _open_root(path: Path) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        _private(fd, directory=True)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _subdirectory(root: int, name: str, *, create: bool) -> int:
    if create:
        with suppress(FileExistsError):
            os.mkdir(name, 0o700, dir_fd=root)
            os.fsync(root)
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
    try:
        _private(fd, directory=True)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _same_root(path: Path, fd: int) -> bool:
    named, opened = os.stat(path, follow_symlinks=False), os.fstat(fd)
    return (named.st_dev, named.st_ino) == (opened.st_dev, opened.st_ino)


def _commit(
    request: CaptureRequest, payload: dict[str, Any], encoded: bytes
) -> CaptureOutcome:
    root = pending = final = file_fd = None
    state = "NOT_COMMITTED"
    try:
        root = _open_root(request.directory)
        pending = _subdirectory(root, ".pending", create=True)
        final = _subdirectory(root, "capsules", create=True)
        temp_name = f"pending-{request.nonce}-{uuid.uuid4().hex}.tmp"
        file_fd = os.open(
            temp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=pending,
        )
        with os.fdopen(os.dup(file_fd), "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.fsync(pending)
        final_name = f"capsule-{request.nonce}.json"
        state = "COMMIT_UNKNOWN"
        try:
            os.link(
                temp_name,
                final_name,
                src_dir_fd=pending,
                dst_dir_fd=final,
                follow_symlinks=False,
            )
        except FileExistsError:
            state = "NOT_COMMITTED"
            raise
        os.fsync(final)
        info = _private(file_fd, directory=False)
        named = os.stat(final_name, dir_fd=final, follow_symlinks=False)
        if not _same_namespace(request.directory, root, final, pending=pending) or (
            named.st_dev,
            named.st_ino,
        ) != (
            info.st_dev,
            info.st_ino,
        ):
            raise ProjectionError("identity", "$storage")
        binding = payload["binding"]
        receipt = CommittedReceipt(
            request.nonce,
            final_name,
            payload["capsule_digest"],
            binding["final_board_digest"],
            binding["final_generated"],
            len(encoded),
            info.st_dev,
            info.st_ino,
        )
        return CaptureOutcome("COMMITTED", request.nonce, receipt)
    except (OSError, ProjectionError):
        return CaptureOutcome(
            state, request.nonce, diagnostics=(gap("conflict", "$storage", "publish"),)
        )
    finally:
        for fd in (file_fd, final, pending, root):
            if fd is not None:
                os.close(fd)


def write_capture(request: CaptureRequest, payload: object) -> CaptureOutcome:
    from .capture import canonical_bytes, validate_capsule

    checked = validate_capsule(payload)
    if checked["nonce"] != request.nonce:
        raise ProjectionError("conflict", "$nonce")
    return _commit(request, checked, canonical_bytes(checked))


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProjectionError("duplicate_key", "$wire")
        result[key] = value
    return result


def _constant(_value: str) -> None:
    raise ProjectionError("number", "$wire")


def _read_final(request: CaptureRequest, receipt: CommittedReceipt) -> dict[str, Any]:
    from .capture import validate_capsule

    root = final = fd = None
    try:
        root = _open_root(request.directory)
        final = _subdirectory(root, "capsules", create=False)
        fd = os.open(
            receipt.final_name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=final,
        )
        raw = _read_bytes(request, receipt, root, fd)
        payload = validate_capsule(
            json.loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_constant)
        )
        _match_receipt(payload, receipt)
        if not _same_namespace(request.directory, root, final):
            raise ProjectionError("identity", "$storage")
        return payload
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise ProjectionError("read", "$storage") from None
    finally:
        for descriptor in (fd, final, root):
            if descriptor is not None:
                os.close(descriptor)


def load_capture(
    directory: Path, *, expected_nonce: str, committed: CommittedReceipt
) -> dict[str, Any]:
    """Receipt must be supplied by the trusted caller, never discovered here."""
    request = CaptureRequest(directory, expected_nonce)
    if type(committed) is not CommittedReceipt:
        raise ProjectionError("receipt", "$storage")
    if (
        committed.schema != "capture-commit/1"
        or committed.state != "COMMITTED"
        or committed.nonce != request.nonce
        or committed.final_name != f"capsule-{request.nonce}.json"
    ):
        raise ProjectionError("receipt", "$storage")
    return _read_final(request, committed)


def _read_bytes(
    request: CaptureRequest, receipt: CommittedReceipt, root: int, fd: int
) -> bytes:
    info = _private(fd, directory=False)
    if (info.st_dev, info.st_ino, info.st_size) != (
        receipt.device,
        receipt.inode,
        receipt.byte_count,
    ) or info.st_size > MAX_BYTES:
        raise ProjectionError("identity", "$storage")
    with os.fdopen(os.dup(fd), "rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) != receipt.byte_count or not _same_root(request.directory, root):
        raise ProjectionError("bound", "$storage")
    return raw


def _match_receipt(payload: dict[str, Any], receipt: CommittedReceipt) -> None:
    observed = (
        payload["nonce"],
        payload["capsule_digest"],
        payload["binding"]["final_generated"],
        payload["binding"]["final_board_digest"],
    )
    expected = (
        receipt.nonce,
        receipt.capsule_digest,
        receipt.final_generated,
        receipt.final_board_digest,
    )
    if observed != expected:
        raise ProjectionError("receipt", "$storage")


def _named_directory(root: int, name: str, fd: int) -> bool:
    named = os.stat(name, dir_fd=root, follow_symlinks=False)
    opened = _private(fd, directory=True)
    return (named.st_dev, named.st_ino) == (opened.st_dev, opened.st_ino)


def _same_namespace(
    path: Path, root: int, final: int, *, pending: int | None = None
) -> bool:
    _private(root, directory=True)
    if not _same_root(path, root) or not _named_directory(root, "capsules", final):
        return False
    return pending is None or _named_directory(root, ".pending", pending)
