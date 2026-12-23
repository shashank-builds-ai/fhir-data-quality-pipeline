"""Quality snapshot capture / diff / gate behaviour."""

import pytest

from fhir_data_quality.snapshot import (
    QualitySnapshot, capture_snapshot, diff_snapshots, format_diff,
    quality_gate,
)


def patient(pid="p1", **overrides):
    resource = {"resourceType": "Patient", "id": pid, "active": True,
                "gender": "female", "birthDate": "1980-01-01"}
    resource.update(overrides)
    return resource


def test_capture_snapshot_counts_resources():
    snap = capture_snapshot([patient("p1"), patient("p2")], label="2026-12-01")
    assert snap.label == "2026-12-01"
    assert snap.resource_counts == {"Patient": 2}
    assert snap.overall["resources"] == 2


def test_identical_snapshots_diff_unchanged_and_gate_passes():
    before = capture_snapshot([patient()], label="before")
    after = capture_snapshot([patient()], label="after")
    diff = diff_snapshots(before, after)
    assert diff.verdict == "unchanged"
    assert all(delta == 0 for delta in diff.score_deltas.values())
    assert quality_gate(diff).passed


def test_new_defect_is_a_regression_and_fails_gate():
    before = capture_snapshot([patient()], label="before")
    after = capture_snapshot([patient(gender="not-a-gender")], label="after")
    diff = diff_snapshots(before, after)
    assert diff.verdict == "regressed"
    assert diff.error_delta >= 1
    assert diff.issue_category_deltas  # some category grew
    gate = quality_gate(diff)
    assert not gate.passed and gate.reasons


def test_fixing_a_defect_is_an_improvement():
    before = capture_snapshot([patient(gender="not-a-gender")], label="before")
    after = capture_snapshot([patient()], label="after")
    diff = diff_snapshots(before, after)
    assert diff.verdict == "improved"
    assert diff.error_delta < 0
    assert quality_gate(diff).passed


def test_resource_count_deltas_track_new_types():
    before = capture_snapshot([patient()], label="before")
    after = capture_snapshot(
        [patient(), patient("p2"),
         {"resourceType": "Observation", "id": "o1", "status": "final",
          "code": {"coding": [{"system": "http://loinc.org",
                               "code": "2345-7"}]},
          "subject": {"reference": "Patient/p1"}}],
        label="after")
    diff = diff_snapshots(before, after)
    assert diff.resource_count_deltas == {"Observation": 1, "Patient": 1}


def test_gate_tolerance_allows_small_drops_but_not_new_errors():
    before = capture_snapshot([patient()], label="before")
    after = capture_snapshot([patient(gender="not-a-gender")], label="after")
    diff = diff_snapshots(before, after)
    # Generous score tolerance still fails on the new error...
    assert not quality_gate(diff, max_score_drop=1.0).passed
    # ...until new errors are explicitly budgeted too.
    assert quality_gate(diff, max_score_drop=1.0, max_new_errors=5).passed


def test_snapshot_json_round_trip(tmp_path):
    snap = capture_snapshot([patient()], label="run-42")
    path = tmp_path / "snap.json"
    snap.save(str(path))
    loaded = QualitySnapshot.load(str(path))
    assert loaded == snap
    assert QualitySnapshot.from_dict(snap.to_dict()) == snap


def test_format_diff_renders_markdown():
    before = capture_snapshot([patient()], label="mon")
    after = capture_snapshot([patient(gender="bogus")], label="tue")
    text = format_diff(diff_snapshots(before, after))
    assert "mon -> tue" in text and "regressed" in text
    assert "| completeness |" in text


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        capture_snapshot([patient()], label="  ")
    with pytest.raises(ValueError):
        QualitySnapshot.from_dict({"label": "x"})
    snap = capture_snapshot([patient()], label="a")
    with pytest.raises(ValueError):
        diff_snapshots(snap, snap, tolerance=-0.1)
    with pytest.raises(ValueError):
        quality_gate(diff_snapshots(snap, snap), max_new_errors=-1)
