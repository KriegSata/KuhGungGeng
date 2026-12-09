from types import SimpleNamespace
from pathlib import Path
import socket

import numpy as np
from PIL import Image
import pytest

pytest.importorskip('ultralytics', reason='Requires optional training dependencies')

from backend.classifier import ExperimentalClassifier
from backend.main import create_app
from backend.config import Settings


def test_live_batch_preserves_full_vectors_and_uses_one_forward(tmp_path, monkeypatch):
    import torch
    checkpoint = tmp_path / 'best.pt'
    checkpoint.write_bytes(b'fixture')
    calls = []
    class Model:
        task = 'classify'
        names = {0: 'b', 1: 'a', 2: 'c'}
        def predict(self, **kwargs):
            calls.append(kwargs)
            assert classifier.lock.locked()
            return [SimpleNamespace(probs=SimpleNamespace(data=torch.tensor(vector)))
                    for vector in [[.8, .15, .05], [.1, .2, .7]]]
    monkeypatch.setattr('backend.classifier.YOLO', lambda *args, **kwargs: Model())
    classifier = ExperimentalClassifier(str(checkpoint), {'a', 'b', 'c'})
    crops = [Image.new('RGB', (40, 30)), Image.new('RGB', (60, 40))]
    assert classifier.classify_batch([]) == [] and calls == []
    scores = classifier.classify_batch(crops, device='cpu')
    assert np.allclose(scores, [[.8, .15, .05], [.1, .2, .7]])
    assert classifier.labels == ['b', 'a', 'c']
    assert len(calls) == 1 and calls[0]['source'] == crops
    assert calls[0]['device'] == 'cpu' and calls[0]['imgsz'] == 224
    with pytest.raises(ValueError, match='batch size'):
        classifier.classify_batch(crops[:1])


def test_native_probabilities_are_not_softmaxed_again(tmp_path, monkeypatch):
    checkpoint = tmp_path / 'best.pt'
    checkpoint.write_bytes(b'fixture')
    calls = []
    class Model:
        task = 'classify'
        names = {0: 'a', 1: 'b'}
        def predict(self, **kwargs):
            calls.append(kwargs)
            return [SimpleNamespace(probs=SimpleNamespace(data=SimpleNamespace(
                cpu=lambda: SimpleNamespace(numpy=lambda: np.array([.95, .05])))))]
    monkeypatch.setattr('backend.classifier.YOLO', lambda *a, **kw: Model())
    classifier = ExperimentalClassifier(str(checkpoint), {'a', 'b'})
    result = classifier.predict(tmp_path / 'image.jpg', [], 2)
    assert result['status'] == 'identified'
    assert result['candidates'][0] == {'species_id': 'a', 'confidence': .95}
    assert result['ood']['detected'] is None
    assert 'not calibrated' in result['confidence_explanation']
    assert calls[0]['imgsz'] == 224
    assert classifier.predict(tmp_path / 'image.jpg', ['underexposed'], 2)['reason'] == 'poor_image_quality'
    with pytest.raises(ValueError, match='registered species'):
        ExperimentalClassifier(str(checkpoint), {'a'})


def test_experimental_checkpoint_is_blocked_in_production(settings):
    from fastapi.testclient import TestClient
    settings.app_env = 'production'
    settings.experimental_classifier = 'best.pt'
    with pytest.raises(RuntimeError, match='local development only'):
        with TestClient(create_app(settings)):
            pass


def test_crab_detector_gates_and_crops_species_inference(tmp_path, monkeypatch):
    import torch

    checkpoint = tmp_path / 'species.pt'
    detector_checkpoint = tmp_path / 'crab.pt'
    checkpoint.write_bytes(b'species')
    detector_checkpoint.write_bytes(b'detector')
    calls = []
    species = SimpleNamespace(
        task='classify', names={0: 'a', 1: 'b'},
        predict=lambda **kwargs: calls.append(kwargs['source'].size) or [
            SimpleNamespace(probs=SimpleNamespace(data=torch.tensor([.95, .05])))
        ],
    )
    detector = SimpleNamespace(task='detect', names={0: 'crab'},
                               predict=lambda **kwargs: [SimpleNamespace(boxes=[])])
    monkeypatch.setattr('backend.classifier.YOLO',
                        lambda path, **kwargs: species if path == str(checkpoint) else detector)
    classifier = ExperimentalClassifier(str(checkpoint), {'a', 'b'},
                                        detector_checkpoint=str(detector_checkpoint))
    image = Image.new('RGB', (100, 80))
    result = classifier.predict(image, [], 2)
    assert result['reason'] == 'no_crab_detected'
    assert result['candidates'] == []
    assert calls == []

    class Boxes:
        conf = torch.tensor([.4, .8])
        xyxy = torch.tensor([[0, 0, 90, 70], [15, 20, 55, 45]])

        def __len__(self):
            return len(self.conf)

    def predict_detection(**kwargs):
        boxes = Boxes()
        if kwargs['source'].size == (90, 70):
            boxes.conf = torch.tensor([.05, .05])
        return [SimpleNamespace(boxes=boxes)]

    detector.predict = predict_detection
    monkeypatch.setattr('backend.crab_guard.photo_warnings', lambda crop: [])
    result = classifier.predict(image, [], 2)
    assert result['candidates'][0]['species_id'] == 'a'
    assert [subject['bounds'] for subject in result['subjects']] == [[.15, .25, .55, .5625]]
    assert calls == [(40, 25)]
    # Crop quality controls classification; full-frame background warnings do
    # not block a well-lit selected subject.
    monkeypatch.setattr('backend.crab_guard.photo_warnings', lambda crop: ['underexposed'])
    result = classifier.predict(image, [], 2)
    assert result['reason'] == 'poor_image_quality'
    assert result['subjects'][0]['candidates'] == []
    assert calls == [(40, 25)]

    detector.predict = lambda **kwargs: [SimpleNamespace(boxes=Boxes())]
    monkeypatch.setattr('backend.crab_guard.photo_warnings', lambda crop: [])
    result = classifier.predict(image, [], 2)
    assert len(result['subjects']) == 2
    assert calls[-2:] == [(40, 25), (90, 70)]
    classifier.verifier = lambda crop: False
    assert classifier.predict(image, [], 2)['reason'] == 'no_crab_detected'
    assert calls[-2:] == [(40, 25), (90, 70)]


@pytest.mark.parametrize('configuration', ['example', 'missing', 'legacy_blank'])
def test_fresh_checkout_uses_bundled_checkpoint(tmp_path, monkeypatch, configuration):
    from fastapi.testclient import TestClient
    import ultralytics

    def no_dns(*args, **kwargs):
        pytest.fail(f"Offline inference tried DNS resolution for {args[0]}")

    original_connect = socket.socket.connect

    def loopback_only(connection, address):
        if isinstance(address, tuple) and address[0] not in {"127.0.0.1", "::1"}:
            pytest.fail(f"Offline inference tried an outbound connection to {address}")
        return original_connect(connection, address)

    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    monkeypatch.setattr(socket.socket, "connect", loopback_only)

    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    env_file = root / '.env.example' if configuration == 'example' else tmp_path / '.env'
    if configuration == 'legacy_blank':
        env_file.write_text('EXPERIMENTAL_CLASSIFIER=\n')
    settings = Settings(
        _env_file=env_file,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'fresh.db'}",
    )
    assert (root / settings.experimental_classifier).is_file()
    with TestClient(create_app(settings)) as client:
        inference = client.app.state.inference
        assert inference.info()['available'] is True
        assert len(inference.info()['species_ids']) == 8
        assert client.get('/api/model').json()['crab_guard']['policy'] == 'local_crab_presence'
        assert inference.detector is not None
        headers = {"X-CSRF-Token": client.get('/api/session').json()["csrf_token"]}
        paths = [
            (root / 'public/images/species/portunus-pelagicus.jpg', True),
            (Path(ultralytics.__file__).parent / 'assets/zidane.jpg', False),
        ]
        for image, is_crab in paths:
            with image.open('rb') as source:
                upload = client.post('/api/uploads', headers=headers,
                                     files={'file': (image.name, source, 'image/jpeg')})
            assert upload.status_code == 201
            response = client.post('/api/predictions', headers=headers,
                                   json={'upload_id': upload.json()['id']})
            assert response.status_code == 201
            result = response.json()
            assert result['image_validation']['passed'] is is_crab
            if is_crab:
                assert result['subjects']
                assert bool(result['candidates']) == (result['status'] == 'identified')
                assert all(0 <= item['confidence'] <= 1 for item in result['candidates'])
            else:
                assert result['reason'] == 'no_crab_detected'
                assert result['candidates'] == []


def test_bundled_model_selection_respects_other_modes():
    assert Settings(_env_file=None, app_env='production').experimental_classifier == ''
    assert Settings(_env_file=None, use_bundled_classifier=False).experimental_classifier == ''
    assert Settings(_env_file=None, model_manifest='approved.json').experimental_classifier == ''
