"""MeetingConverter's architecture inventory and ratchet baseline."""

from tools.meeting_quality import inspect, regressions


def test_anti_trick_gates_cover_the_owner_source():
    report = inspect()
    assert not report.cycles
    assert report.metrics["max_file_lines"] <= 500
    findings, omissions = regressions(report)
    assert not omissions, omissions
    assert not findings, findings
