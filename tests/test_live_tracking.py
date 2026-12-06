import pytest

pytest.importorskip("ultralytics")
pytest.importorskip("lap")

from backend.live_tracking import LiveTrackers


def subject(score=.9, left=.1):
    return {"bounds": [left, .1, left + .3, .4], "detection_confidence": score,
            "species_id": "mud", "name": "Mud crab"}


def test_recovery_low_score_and_hidden_predictions():
    trackers = LiveTrackers()
    crab = subject()
    first = trackers.update("owner", "camera", [crab], [crab])[0]
    weak = subject(.3, .11)
    recovered = trackers.update("owner", "camera", [weak], [weak])[0]
    assert recovered["track_id"] == first["track_id"]
    assert trackers.update("owner", "camera", [], []) == []
    assert trackers.update("owner", "camera", [crab], [crab])[0]["track_id"] == first["track_id"]
    # Tracking cannot publish a detection that failed the display policy.
    assert trackers.update("owner", "camera", [crab], []) == []


def test_camera_isolation_and_expiry():
    trackers = LiveTrackers()
    crab = subject()
    first = trackers.update("a", "camera", [crab], [crab])[0]
    second = trackers.update("b", "camera", [crab], [crab])[0]
    assert trackers.entries[("a", "camera")][1] is not trackers.entries[("b", "camera")][1]
    assert trackers.update("a", "camera", [crab], [crab])[0]["track_id"] == first["track_id"]
    _, tracker = trackers.entries[("a", "camera")]
    trackers.entries[("a", "camera")] = (0, tracker)
    trackers.update("a", "camera", [crab], [crab])
    assert trackers.entries[("a", "camera")][1] is not tracker


def test_fast_motion_with_small_overlap_keeps_identity():
    trackers = LiveTrackers()
    first = subject(.8, .1)
    moved = subject(.55, .32)
    identity = trackers.update("owner", "camera", [first], [first])[0]["track_id"]
    assert trackers.update("owner", "camera", [moved], [moved])[0]["track_id"] == identity
