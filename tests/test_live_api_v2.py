from types import SimpleNamespace
import uuid

from sqlalchemy import select

from backend.db import Prediction, Upload
from backend.live_pipeline import LivePipeline
from backend.live_decisions import LivePolicy
from test_live_pipeline import FakeAdapter, FakeAssociator


class ApiAdapter(FakeAdapter):
    def metadata(self):
        result = super().metadata()
        result['labels'] = ('scylla-serrata', 'portunus-pelagicus', 'scylla-olivacea')
        return result


def configure(client, settings):
    settings.live_pipeline_v2 = True
    adapter = ApiAdapter()
    client.app.state.inference = SimpleNamespace(info=lambda: dict(available=True))
    client.app.state.live_pipeline = LivePipeline(LivePolicy(buffer_seconds=0), associator_factory=FakeAssociator)
    client.app.state.live_adapter_factory = lambda inference, device, detector_device: adapter
    return adapter


def frame(client, photo, camera, seq=0, **extra):
    data = dict(stream_id=str(camera), sequence=str(seq), capture_ms=str(seq*100), schema_version='shellfie.live.v2')
    data.update(extra)
    return client.post('/api/live-identification-v2', data=data, files={'file': ('frame.jpg', photo, 'image/jpeg')})


def test_v2_is_opt_in_and_rejects_bad_csrf(client, settings, photo):
    assert frame(client, photo, uuid.uuid4()).status_code == 503
    configure(client, settings)
    response = client.post('/api/live-identification-v2', headers={'X-CSRF-Token': 'wrong'})
    assert response.status_code == 403


def test_v2_decisions_are_server_owned_ordered_and_ephemeral(client, settings, photo):
    adapter = configure(client, settings)
    camera = uuid.uuid4()
    for seq in range(3):
        response = frame(client, photo, camera, seq)
        assert response.status_code == 200, response.text
    result = response.json()
    assert result['schema_version'] == 'shellfie.live.v2'
    assert result['subjects'][0]['species_id'] == 'scylla-serrata'
    assert result['subjects'][0]['name'] == 'Giant mud crab'
    assert result['subjects'][0]['decision'] == 'identified'
    assert result['subjects'][0]['fresh_update_count'] == 3
    assert frame(client, photo, camera, 2).status_code == 409
    assert adapter.batches == [1, 1, 1]
    next_camera = frame(client, photo, uuid.uuid4()).json()
    assert next_camera['stream_generation'] != result['stream_generation']
    assert next_camera['subjects'][0]['decision'] == 'checking'
    assert 'probabilities' not in result['subjects'][0]
    with client.app.state.sessions() as db:
        assert db.scalars(select(Upload)).first() is None
        assert db.scalars(select(Prediction)).first() is None


def test_v2_requires_versioned_finite_camera_metadata(client, settings, photo):
    configure(client, settings)
    for fields in [dict(schema_version='old'), dict(sequence='-1'), dict(capture_ms='NaN'),
                   dict(capture_ms='Infinity'), dict(stream_id=str(uuid.UUID(int=0)))]:
        assert frame(client, photo, uuid.uuid4(), **fields).status_code == 422


def test_v2_inference_failure_is_sanitized_and_old_history_cannot_survive(client, settings, photo):
    adapter = configure(client, settings)
    camera = uuid.uuid4()
    first = frame(client, photo, camera).json()
    adapter.fail = True
    failed = frame(client, photo, camera, 1)
    assert failed.status_code == 503 and 'fixture' not in failed.text
    adapter.fail = False
    recovered = frame(client, photo, camera, 2).json()
    assert recovered['stream_generation'] != first['stream_generation']
    assert recovered['subjects'][0]['fresh_update_count'] == 1


def test_v2_only_sends_a_crop_when_camera_opts_in(client, settings, photo):
    from test_live_pipeline import GeminiStub

    adapter = configure(client, settings)
    adapter.vectors = [[.63, .27, .10]]
    gemini = GeminiStub()
    client.app.state.live_pipeline.gemini = gemini
    local_camera, assisted_camera = uuid.uuid4(), uuid.uuid4()
    for seq in range(3):
        assert frame(client, photo, local_camera, seq).status_code == 200
    assert not gemini.futures
    first = frame(client, photo, assisted_camera, 0, gemini_opt_in='true')
    assert first.status_code == 200
    checking = frame(client, photo, assisted_camera, 1, gemini_opt_in='true').json()
    assert checking['subjects'][0]['reason'] == 'gemini_checking'
    gemini.futures[0].set_result('scylla-serrata')
    result = frame(client, photo, assisted_camera, 2, gemini_opt_in='true').json()
    assert result['subjects'][0]['source'] == 'gemini_assisted'
    local = frame(client, photo, assisted_camera, 3).json()
    assert local['stream_generation'] != result['stream_generation']
    assert 'source' not in local['subjects'][0]
