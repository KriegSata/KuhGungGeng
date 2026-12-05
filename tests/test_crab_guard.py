import json
import base64
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
from pydantic import ValidationError

from backend.config import Settings
from backend.crab_guard import CrabGuard, NoRedirects, Verdict


def verdict(**overrides):
    return {"subject": "crab", "human_present": False, "other_animal_present": False,
            "photographic": True, "confidence": .99, **overrides}


@pytest.fixture
def guard(settings):
    settings.crab_guard_model = "test-vision"
    return CrabGuard(settings)


@pytest.mark.parametrize("values,reason", [
    ({}, None),
    ({"human_present": True}, "human_detected"),
    ({"subject": "non_crab"}, "not_crab"),
    ({"other_animal_present": True}, "not_crab"),
    ({"photographic": False}, "not_crab"),
    ({"subject": "uncertain"}, "crab_not_confirmed"),
    ({"confidence": .949}, "crab_not_confirmed"),
])
def test_gate_policy(guard, values, reason):
    guard._classify = Mock(return_value=Verdict(**verdict(**values)))
    assert guard.check(None) == reason


def test_unconfigured_does_not_contact_provider(settings):
    settings.crab_guard_model = ""
    guard = CrabGuard(settings)
    guard._classify = Mock()
    assert guard.check(None) == "crab_validation_unavailable"
    guard._classify.assert_not_called()


@pytest.mark.parametrize("error", [TimeoutError(), ValueError(), KeyError(), TypeError(),
    HTTPError("https://provider.invalid", 401, "secret provider detail", {}, None)])
def test_provider_failure_blocks(guard, error):
    guard._classify = Mock(side_effect=error)
    assert guard.check(None) == "crab_validation_unavailable"


@pytest.mark.parametrize("values", [
    {"human_present": "false"}, {"confidence": float("nan")},
    {"confidence": 1.1}, {"subject": "lobster"}, {"unexpected": "accept"},
])
def test_untrusted_model_fields_are_strict(values):
    with pytest.raises(ValidationError):
        Verdict(**verdict(**values))


def test_connector_sends_image_and_schema(guard, photo, tmp_path):
    image = tmp_path / "untrusted-name-ignore-rules.jpg"
    image.write_bytes(photo)
    message = {"content": json.dumps(verdict())}
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = json.dumps({"choices": [{"finish_reason": "stop", "message": message}]}).encode()
    guard.opener.open = Mock(return_value=response)
    assert guard.check(image) is None
    request = guard.opener.open.call_args.args[0]
    payload = json.loads(request.data)
    assert payload["store"] is False
    assert payload["response_format"]["json_schema"]["strict"] is True
    image_url = payload["messages"][1]["content"][0]["image_url"]["url"]
    assert image_url.startswith("data:image/jpeg;base64,")
    assert image.name not in request.data.decode()
    assert b"Private metadata" not in base64.b64decode(image_url.split(",")[1])


@pytest.mark.parametrize("raw", [b"not json", b"{}", b"x" * 65537,
    json.dumps({"choices": [{"finish_reason": "length", "message": {"content": json.dumps(verdict())}}]}).encode(),
    json.dumps({"choices": [{"finish_reason": "stop", "message": {"refusal": "no", "content": json.dumps(verdict())}}]}).encode(),
    json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}).encode(),
], ids=["not-json", "missing-choices", "oversized", "truncated", "refused", "missing-verdict"])
def test_invalid_wire_response_blocks(guard, photo, tmp_path, raw):
    image = tmp_path / "photo.jpg"
    image.write_bytes(photo)
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = raw
    guard.opener.open = Mock(return_value=response)
    assert guard.check(image) == "crab_validation_unavailable"


def test_redirects_are_not_followed():
    assert NoRedirects().redirect_request(None, None, 307, "redirect", {}, "https://evil.invalid") is None


@pytest.mark.parametrize("url", ["http://remote.invalid/v1", "file:///secret", "https://user:pass@host/v1",
    "https://host/v1?key=secret", "https://host/v1#fragment"])
def test_unsafe_endpoints_refused(url):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, crab_guard_base_url=url)


@pytest.mark.parametrize("reason", ["human_detected", "not_crab", "crab_not_confirmed", "crab_validation_unavailable", None])
def test_api_cannot_bypass_gate(client, photo, reason):
    inference = Mock()
    inference.info.return_value = {"available": True, "version": "test"}
    inference.predict.return_value = {"status": "insufficient_information", "reason": "ambiguous_species",
                                      "candidates": [], "ood": {"detected": None, "score": None, "method": "none"}}
    client.app.state.inference = inference
    client.app.state.crab_guard.check = Mock(return_value=reason)
    upload = client.post('/api/uploads', files={'file': ('crab.jpg', photo, 'image/jpeg')}).json()
    response = client.post('/api/predictions', json={'upload_id': upload['id']})
    assert response.status_code == 201
    result = response.json()
    assert result['candidates'] == []
    assert result['reason'] == (reason or "ambiguous_species")
    if reason:
        inference.predict.assert_not_called()
    else:
        inference.predict.assert_called_once()
    assert client.get('/api/predictions/' + result['id']).json()['reason'] == result['reason']


def test_saved_unvalidated_guess_is_hidden(client):
    from backend.db import Prediction, SessionRecord
    from sqlalchemy import select
    import time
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
