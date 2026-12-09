from pathlib import Path

import pytest


def test_reader_requires_trusted_receipt_even_for_complete_temp(tmp_path: Path) -> None:
    from orchestra.dashboard.capture_store import load_capture

    with pytest.raises((ValueError, TypeError)):
        load_capture(tmp_path, expected_nonce="a" * 32, committed=None)


def test_bad_request_nonce_is_rejected_before_filesystem_io(tmp_path: Path) -> None:
    from orchestra.dashboard.capture_store import CaptureRequest

    with pytest.raises(ValueError):
        CaptureRequest(tmp_path, "../unsafe")
    assert list(tmp_path.iterdir()) == []


def capture_once(tmp_path: Path, nonce: str = "a" * 32) -> object:
    from test_dashboard_capture import source_shape, source_stamps

    from orchestra.dashboard.capture import prepare_capture, seal_capture
    from orchestra.dashboard.capture_store import CaptureRequest

    request = CaptureRequest(tmp_path, nonce)
    pending = prepare_capture(
        [source_shape()], {}, request=request, source_hashes=source_stamps(), clock=1
    )
    return seal_capture(
        pending,
        public={
            "generated": "2026-10-27T20:00:00.000001Z",
            "board_digest": "c" * 64,
            "invariants": [],
        },
        emitted_at="2026-10-27T20:00:00.000001Z",
    )


def test_committed_roundtrip_keeps_temp_private_and_partial(tmp_path: Path) -> None:
    import stat

    from orchestra.dashboard.capture_store import load_capture

    outcome = capture_once(tmp_path)
    assert outcome.state == "COMMITTED" and outcome.receipt
    payload = load_capture(tmp_path, expected_nonce="a" * 32, committed=outcome.receipt)
    assert payload["coverage"]["full_replay_ready"] is False
    assert payload["coverage"]["baseline_reproduced"] == "NOT_RUN"
    assert list((tmp_path / ".pending").glob("*.tmp"))
    final = tmp_path / "capsules" / outcome.receipt.final_name
    assert stat.S_IMODE(final.stat().st_mode) == 0o600
    assert "report" not in payload["input"]["raw_items"][0]["children"][0]


def test_collision_never_reuses_receipt_or_overwrites_final(tmp_path: Path) -> None:
    first = capture_once(tmp_path)
    final = tmp_path / "capsules" / first.receipt.final_name
    before = final.read_bytes()
    second = capture_once(tmp_path)
    assert second.state == "NOT_COMMITTED" and second.receipt is None
    assert final.read_bytes() == before
    assert len(list((tmp_path / ".pending").glob("*.tmp"))) == 2


def test_post_link_fsync_failure_is_unknown_and_unconsumable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    from orchestra.dashboard.capture_store import load_capture

    real_link, real_fsync = os.link, os.fsync
    linked = False

    def link(*args: object, **kwargs: object) -> None:
        nonlocal linked
        real_link(*args, **kwargs)
        linked = True

    def fsync(fd: int) -> None:
        if linked:
            raise OSError("synthetic failure")
        real_fsync(fd)

    monkeypatch.setattr(os, "link", link)
    monkeypatch.setattr(os, "fsync", fsync)
    outcome = capture_once(tmp_path)
    assert outcome.state == "COMMIT_UNKNOWN" and outcome.receipt is None
    assert list((tmp_path / "capsules").glob("*.json"))
    assert list((tmp_path / ".pending").glob("*.tmp"))
    with pytest.raises(ValueError):
        load_capture(tmp_path, expected_nonce="a" * 32, committed=outcome.receipt)


def test_complete_temp_wrong_name_and_untrusted_receipt_are_rejected(
    tmp_path: Path,
) -> None:
    from dataclasses import asdict, replace

    from orchestra.dashboard.capture_store import load_capture

    outcome = capture_once(tmp_path)
    for receipt in (
        None,
        asdict(outcome.receipt),
        replace(outcome.receipt, nonce="b" * 32),
        replace(outcome.receipt, final_name="../.pending/full.tmp"),
        replace(outcome.receipt, capsule_digest="d" * 64),
        replace(outcome.receipt, inode=outcome.receipt.inode + 1),
    ):
        with pytest.raises(ValueError):
            load_capture(tmp_path, expected_nonce="a" * 32, committed=receipt)


def test_symlink_namespace_is_never_followed(tmp_path: Path) -> None:
    target = tmp_path / "private"
    target.mkdir(mode=0o700)
    (tmp_path / "capsules").symlink_to(target, target_is_directory=True)
    outcome = capture_once(tmp_path)
    assert outcome.state == "NOT_COMMITTED"
    assert list(target.iterdir()) == []


@pytest.mark.parametrize("namespace", ["capsules", ".pending"])
def test_final_namespace_replacement_after_link_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, namespace: str
) -> None:
    import os

    real_link, real_fsync = os.link, os.fsync
    linked = replaced = False

    def link(*args: object, **kwargs: object) -> None:
        nonlocal linked
        real_link(*args, **kwargs)
        linked = True

    def fsync(fd: int) -> None:
        nonlocal replaced
        real_fsync(fd)
        if linked and not replaced:
            replaced = True
            (tmp_path / namespace).rename(tmp_path / ("old-" + namespace))
            (tmp_path / namespace).mkdir(mode=0o700)

    monkeypatch.setattr(os, "link", link)
    monkeypatch.setattr(os, "fsync", fsync)
    outcome = capture_once(tmp_path)
    assert outcome.state == "COMMIT_UNKNOWN" and outcome.receipt is None
    assert list((tmp_path / ("old-" + namespace)).iterdir())
    assert not list((tmp_path / namespace).iterdir())


def test_prelink_fsync_failure_keeps_only_private_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        import stat

        if stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("synthetic fsync failure")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    outcome = capture_once(tmp_path)
    assert outcome.state == "NOT_COMMITTED" and outcome.receipt is None
    assert list((tmp_path / ".pending").glob("*.tmp"))
    assert not list((tmp_path / "capsules").glob("*.json"))


@pytest.mark.parametrize("mutation", ["symlink", "mode"])
def test_reader_rejects_final_symlink_and_wrong_mode(
    tmp_path: Path, mutation: str
) -> None:
    from orchestra.dashboard.capture_store import load_capture

    outcome = capture_once(tmp_path)
    final = tmp_path / "capsules" / outcome.receipt.final_name
    if mutation == "symlink":
        original = final.with_name("saved.json")
        final.rename(original)
        final.symlink_to(original.name)
    else:
        final.chmod(0o640)
    with pytest.raises(ValueError):
        load_capture(tmp_path, expected_nonce="a" * 32, committed=outcome.receipt)
