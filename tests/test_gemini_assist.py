import base64
from io import BytesIO
import json
from threading import Event
from urllib.error import URLError

from PIL import Image

from backend.config import Settings
from backend.gemini_assist import GeminiAssist


def test_gemini_assist_sends_bounded_metadata_free_crop_and_never_queues(monkeypatch):
    started, release = Event(), Event()
    seen = []

    def reply(request, timeout):
        seen.append(request)
        started.set()
        assert release.wait(5)
        assert timeout == 4
        return BytesIO(json.dumps({"candidates": [{
            "finishReason": "STOP", "content": {"parts": [{"text": '{"species_id":"ranina-ranina"}'}]},
        }]}).encode())

    monkeypatch.setattr('backend.gemini_assist.urlopen', reply)
    assist = GeminiAssist('fixture-key', Settings(_env_file=None).gemini_model)
    image = Image.new('RGB', (1200, 800))
    image.info['exif'] = b'private metadata'
    labels = ('ranina-ranina', 'scylla-serrata')
    try:
        pending = assist.submit(image, labels)
        assert started.wait(5)
        assert not pending.done()
        assert assist.submit(image, labels) is None
        release.set()
        assert pending.result(timeout=5) == 'ranina-ranina'
        assert assist.submit(image, labels) is None
    finally:
        release.set()
        assist.close()
    request, = seen
    assert request.full_url == 'https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent'
    assert request.get_header('X-goog-api-key') == 'fixture-key'
    assert 'fixture-key' not in request.data.decode()
    data = json.loads(request.data)
    assert data['generationConfig']['thinkingConfig'] == {'thinkingLevel': 'LOW'}
    parts = data['contents'][0]['parts']
    with Image.open(BytesIO(base64.b64decode(parts[1]['inlineData']['data']))) as sent:
        assert sent.size == (768, 512) and 'exif' not in sent.info


def test_gemini_assist_falls_back_when_provider_is_unreachable(monkeypatch, caplog):
    def reply(*args, **kwargs):
        raise URLError('private diagnostic fixture-key')

    monkeypatch.setattr('backend.gemini_assist.urlopen', reply)
    assist = GeminiAssist('fixture-key', 'gemini-3.1-flash-lite')
    try:
        assert assist.submit(Image.new('RGB', (32, 32)), ('a', 'b')).result(timeout=5) is None
    finally:
        assist.close()
    assert 'Gemini crop check unavailable' in caplog.text
    assert 'fixture-key' not in caplog.text
