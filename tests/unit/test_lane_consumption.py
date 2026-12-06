from io import BytesIO

import pytest

from orchestra.lane_consumption import aggregate_by_area, observe_lane


def observe(
    provider: str,
    stderr: bytes = b"",
    events: bytes = b"",
    area: str = "engineering",
    lane: str = "synthetic",
):
    return observe_lane(lane, area, provider, BytesIO(stderr), BytesIO(events))


def test_codex_sums_completed_turns_without_double_counting():
    row = observe(
        "codex",
        b"wall=90\nEXIT=0\n",
        b'{"type":"thread.started"}\n'
        b'{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":5,'
        b'"cached_input_tokens":8,"reasoning_output_tokens":3}}\n'
        b'{"type":"turn.completed","usage":{"input_tokens":3,"output_tokens":2}}\n',
    )
    assert row.duration_minutes == 1.5
    assert row.tokens == 20


def test_claude_counts_result_only_and_includes_cache():
    row = observe(
        "claude",
        events=b'{"type":"assistant","message":{"usage":{"input_tokens":20}}}\n'
        b'{"type":"result","usage":{"input_tokens":2,"output_tokens":3,'
        b'"cache_creation_input_tokens":4,"cache_read_input_tokens":5}}\n',
    )
    assert row.duration_minutes is None
    assert row.tokens == 14


def test_pi_reports_real_duration_and_leaves_token_usage_unavailable():
    row = observe(
        "pi", b"wall=120\nEXIT=1\n", b'{"type":"result","usage":{"totalTokens":45}}\n'
    )
    assert (row.duration_minutes, row.tokens) == (2, None)


@pytest.mark.parametrize(
    "events",
    [
        b"",
        b"invalid\n",
        b'{"type":"turn.completed","usage":{"input_tokens":1}}\n',
        b'{"type":"turn.completed","usage":{"input_tokens":true,"output_tokens":1}}\n',
        b'{"type":"turn.completed","usage":{"input_tokens":-1,"output_tokens":2}}\n',
        b'{"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":2}}\n'
        b'{"type":"turn.started"}\n',
        b'{"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":2}}\n'
        b'{"type":"turn.completed","usage":{}}\n',
    ],
)
def test_missing_or_unusable_token_data_preserves_duration(events):
    row = observe("codex", b"wall=60\nEXIT=0\n", events)
    assert (row.duration_minutes, row.tokens) == (1, None)


def test_unreadable_sources_and_incomplete_wall_do_not_raise():
    closed_stream = BytesIO()
    closed_stream.close()
    row = observe_lane(
        "synthetic", "engineering", "codex", closed_stream, closed_stream
    )
    assert (row.duration_minutes, row.tokens) == (None, None)
    assert observe("unknown", stderr=b"wall=45\n").duration_minutes is None
    assert observe_lane("synthetic", "engineering", "codex", None, None) == row


def test_aggregation_reports_coverage_and_preserves_measured_zero():
    rows = [
        observe("pi", b"wall=90\nEXIT=0\n", lane="first"),
        observe("codex", lane="second"),
        observe(
            "codex",
            b"wall=0\nEXIT=0\n",
            b'{"type":"turn.completed","usage":{"input_tokens":0,"output_tokens":0}}\n',
            lane="third",
        ),
        observe("unknown", area="operations", lane="fourth"),
    ]
    areas = aggregate_by_area(rows)
    assert areas["engineering"].lane_count == 3
    assert areas["engineering"].duration_minutes == 1.5
    assert areas["engineering"].duration_lane_count == 2
    assert areas["engineering"].tokens == 0
    assert areas["engineering"].token_lane_count == 1
    assert areas["operations"].duration_minutes is None
    assert areas["operations"].tokens is None


def test_stderr_read_failure_preserves_attested_tokens():
    class UnavailableStream(BytesIO):
        def __iter__(self):
            raise OSError("fixture: unavailable source")

    events = BytesIO(
        b'{"type":"turn.completed","usage":{"input_tokens":2,"output_tokens":5}}\n'
    )
    row = observe_lane("synthetic", "engineering", "codex", UnavailableStream(), events)
    assert (row.duration_minutes, row.tokens) == (None, 7)


def test_partial_claude_cache_usage_leaves_total_unknown():
    row = observe(
        "claude",
        events=b'{"type":"result","usage":{"input_tokens":2,"output_tokens":3,'
        b'"cache_creation_input_tokens":4}}\n',
    )
    assert row.tokens is None
