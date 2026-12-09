import time
import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
from sqlalchemy import select

from backend.config import Settings
from backend.db import Prediction, SessionRecord, Upload
from backend.main import public_prediction
from ml.annotate_crabs import load_proposer


def test_live_frames_use_crab_policy_without_saving_observations(client, photo, settings):
    inference = Mock()
    inference.info.return_value = {"available": True}
    candidates = [{"species_id": "scylla-serrata", "confidence": .95}]
    inference.predict.side_effect = [
        {"status": "identified", "reason": None, "candidates": candidates, "subjects": [
            {"status": "identified", "bounds": [.2, .3, .7, .8], "candidates": candidates},
            {"status": "insufficient_information", "bounds": [0, 0, .1, .1], "candidates": []},
        ]},
        {"status": "insufficient_information", "reason": "no_crab_detected", "candidates": []},
        {"status": "insufficient_information", "reason": "ambiguous_species", "candidates": [], "subjects": [
            {"status": "insufficient_information", "reason": "ambiguous_species",
             "bounds": [.2, .3, .7, .8], "candidates": []},
        ]},
    ]
    client.app.state.inference = inference
    frame = {"file": ("frame.jpg", photo, "image/jpeg")}
    assert client.post("/api/live-identification", files=frame, headers={"X-CSRF-Token": "bad"}).status_code == 403
    first = client.post("/api/live-identification", files=frame)
    assert first.status_code == 200
    assert first.json() == {"reason": None, "subjects": [
        {"species_id": "scylla-serrata", "name": "Giant mud crab", "bounds": [.2, .3, .7, .8], "track_id": 1},
    ]}
    assert client.post("/api/live-identification", files=frame).json() == {"subjects": [], "reason": "no_crab_detected"}
    settings.experimental_crab_verifier = "configured-by-test"
    assert client.post("/api/live-identification", files=frame).json() == {
        "reason": "ambiguous_species", "subjects": [
            {"bounds": [.2, .3, .7, .8], "species_id": None, "name": None, "track_id": 1},
        ],
    }
    with client.app.state.sessions() as db:
        assert db.scalars(select(Upload)).first() is None
        assert db.scalars(select(Prediction)).first() is None


def test_active_verifier_requires_saved_guesses_to_be_rechecked():
    candidates = [{"species_id": "ocypode-ceratophthalma", "confidence": .76}]
    saved = {"status": "identified", "reason": None, "model_version": "before-verifier",
             "candidates": candidates, "subjects": [{"status": "identified", "candidates": candidates}],
             "image_validation": {"passed": True, "policy_version": 4}}
    assert public_prediction(saved, "before-verifier")["candidates"] == candidates
    result = public_prediction(saved, "with-verifier")
    assert result["reason"] == "crab_validation_required"
    assert result["candidates"] == result["subjects"] == []


def test_legacy_online_settings_are_ignored(monkeypatch):
    monkeypatch.setenv("CRAB_GUARD_BASE_URL", "https://provider.invalid")
    monkeypatch.setenv("CRAB_GUARD_MODEL", "old-vision-model")
    settings = Settings(_env_file=None)
    assert "crab_guard_base_url" not in settings.model_dump()
    assert "crab_guard_model" not in settings.model_dump()
    assert settings.experimental_classifier


def test_missing_checkpoint_fails_before_model_loading(tmp_path):
    with pytest.raises(FileNotFoundError, match="yoloe-26m-seg.pt"):
        load_proposer(tmp_path / "config.json")


@pytest.mark.parametrize("error, reason", [
    (None, "no_crab_detected"),
    (RuntimeError("sensitive local error"), "crab_validation_unavailable"),
])
def test_local_gate_abstains_before_onnx_inference(client, photo, error, reason):
    inference = Mock()
    inference.info.return_value = {"available": True, "version": "test"}
    client.app.state.inference = inference
    client.app.state.detector = Mock()
    client.app.state.detector.predict.return_value = [SimpleNamespace(boxes=[])]
    client.app.state.detector.predict.side_effect = error
    client.app.state.detector_confidence = .26
    upload = client.post('/api/uploads', files={'file': ('crab.jpg', photo, 'image/jpeg')}).json()
    response = client.post('/api/predictions', json={'upload_id': upload['id']})
    assert response.status_code == 201
    result = response.json()
    assert result["reason"] == reason
    assert result["candidates"] == []
    assert result["image_validation"]["passed"] is False
    inference.predict.assert_not_called()
    assert "sensitive" not in response.text


def test_saved_unvalidated_guess_is_hidden(client):
    identity = 'legacy-prediction'
    with client.app.state.sessions.begin() as db:
        user = db.scalars(select(SessionRecord)).first().token_hash
        db.add(Prediction(id=identity, owner=user, upload_id='old-upload', result={
            'id': identity, 'status': 'identified', 'reason': None, 'created_at': time.time(),
            'candidates': [{'species_id': 'charybdis-feriata', 'confidence': .92}],
        }))
    detail = client.get('/api/predictions/' + identity).json()
    history = client.get('/api/predictions').json()['items'][0]
    for result in [detail, history]:
        assert result['reason'] == 'crab_validation_required'
        assert result['candidates'] == []


def test_inconclusive_species_cannot_publish_a_crab_detection(client, photo):
    inference = Mock()
    inference.info.return_value = {"available": True, "version": "test"}
    verdict = {"status": "insufficient_information", "reason": "ambiguous_species", "candidates": []}
    inference.predict.return_value = {**verdict, "subjects": [{**verdict, "bounds": [0, 0, 1, 1]}]}
    client.app.state.inference = inference
    upload = client.post("/api/uploads", files={"file": ("fish.jpg", photo, "image/jpeg")}).json()
    result = client.post("/api/predictions", json={"upload_id": upload["id"]}).json()
    with client.app.state.sessions.begin() as db:
        saved = db.get(Prediction, result["id"])
        saved.result = {**saved.result, **inference.predict.return_value,
                        "image_validation": {"passed": True, "policy_version": 4}}
    for entry in [result, client.get("/api/predictions/" + result["id"]).json(),
                  client.get("/api/predictions").json()["items"][0]]:
        assert entry["reason"] == "crab_not_confirmed"
        assert entry["subjects"] == entry["candidates"] == []
        assert entry["image_validation"]["passed"] is False


@pytest.mark.parametrize("other_species", ["scylla-serrata", "charybdis-feriata"])
def test_combines_views_and_deletes_all_photos(client, photo, other_species):
    stream = io.BytesIO()
    Image.new("RGB", (640, 480), "green").save(stream, "JPEG")
    ids = [client.post("/api/uploads", files={"file": ("view.jpg", content, "image/jpeg")}).json()["id"]
           for content in (photo, stream.getvalue(), photo)]
    inference = Mock()
    inference.info.return_value = {"available": True, "version": "test"}
    client.app.state.inference = inference

    def result(species):
        candidates = [{"species_id": species, "confidence": .9}]
        return {"status": "identified", "reason": None, "candidates": candidates,
                "subjects": [{"status": "identified", "reason": None, "candidates": candidates,
                              "bounds": [0, 0, 1, 1]}]}

    inference.predict.side_effect = [result("scylla-serrata"), result(other_species)]
    response = client.post("/api/predictions", json={"upload_id": ids[0], "additional_upload_ids": ids[1:]})
    assert response.status_code == 201
    body = response.json()
    assert body["upload_ids"] == ids
    assert inference.predict.call_count == 2
    if other_species == "scylla-serrata":
        assert body["candidates"][0]["species_id"] == "scylla-serrata"
    else:
        assert body["reason"] == "conflicting_views"
        assert body["candidates"] == []
    assert client.delete("/api/predictions/" + body["id"]).status_code == 204
    assert all(client.get(f"/api/uploads/{identity}/image").status_code == 404 for identity in ids)
