"""Check that both Claude sources and Codex map to the same percent scale."""

import runpy
from pathlib import Path

AI_USAGE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin/ai-usage"))


def test_claude_sources_report_percent_on_the_same_scale():
    # /api/oauth/usage reports 0-100; the stream-json rate_limit_event reports 0-1.
    from_login = AI_USAGE["claude_windows_from_usage"](
        {
            "five_hour": {"utilization": 7.0, "resets_at": "2026-12-01T17:30:00+00:00"},
            "seven_day": {
                "utilization": 74.0,
                "resets_at": "2026-12-01T21:00:00+00:00",
            },
            "seven_day_opus": None,
        }
    )
    from_probe = AI_USAGE["claude_windows_from_event"](
        {
            "type": "rate_limit_event",
            "rate_limit_info": {
                "unifiedWindows": {
                    "five_hour": {"utilization": 0.07, "resetsAt": 1796146200},
                    "seven_day": {"utilization": 0.74, "resetsAt": 1796158800},
                }
            },
        }
    )
    for windows in (from_login, from_probe):
        assert [(w["name"], w["used_percent"]) for w in windows] == [
            ("five_hour", 7.0),
            ("seven_day", 74.0),
        ]
    assert from_probe[1]["resets_at"] == "2026-12-01T21:00:00+00:00"


def test_codex_windows_are_named_by_duration_not_slot():
    # A weekly-only plan reports its weekly window in the primary slot.
    report = AI_USAGE["codex_from_rate_limits"](
        {
            "rateLimits": {
                "planType": "pro",
                "primary": {
                    "usedPercent": 18,
                    "windowDurationMins": 10080,
                    "resetsAt": 1796198421,
                },
                "secondary": None,
            }
        }
    )
    assert [(w["name"], w["used_percent"]) for w in report["windows"]] == [
        ("seven_day", 18.0)
    ]
    assert report["reset_credits"] is None  # absent summary is unknown, not zero
