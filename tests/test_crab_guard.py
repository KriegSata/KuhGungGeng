import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import select

from backend.config import Settings
from backend.db import Prediction, SessionRecord
from ml.annotate_crabs import load_proposer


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
