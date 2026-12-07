import hashlib
import json

from PIL import Image
import pytest

from scripts import live_trial
from scripts.live_trial_server import allow_loopback


def test_offline_guard_allows_localhost_and_denies_external_sockets_and_dns():
    for address in [('127.0.0.1', 8181), ('::1', 8181), ('localhost', 8181)]:
        allow_loopback('socket.connect', (None, address))
    for host in ['localhost', '127.0.0.1', '::1', None]:
        allow_loopback('socket.getaddrinfo', (host, 8181))
    for address in [('1.1.1.1', 443), ('example.com', 443), ('192.168.1.1', 80)]:
        with pytest.raises(OSError, match='Offline trial'):
            allow_loopback('socket.connect', (None, address))
    with pytest.raises(OSError, match='DNS'):
        allow_loopback('socket.getaddrinfo', ('example.com', 443))


def test_replay_selection_uses_only_checksum_verified_validation_photos(tmp_path, monkeypatch):
    root = tmp_path / 'data/curation/crab-training-frozen-v2'
    root.mkdir(parents=True)
    rows = []
    for number, species in enumerate(['a', 'a', 'b', 'b']):
        path = tmp_path / f'{number}.jpg'
        Image.new('RGB', (640, 480), 'green').save(path)
        rows.append(dict(asset_id=str(number), split='validation', source_root=str(tmp_path), source=path.name,
                         sha256=hashlib.sha256(path.read_bytes()).hexdigest(), objects=[dict(species_id=species)]))
    # Missing sealed pixels would fail if replay tried to load them.
    for split in ['train', 'calibration', 'test']:
        rows.append(dict(asset_id=split, split=split))
    manifest = root / 'frozen.jsonl'
    manifest.write_text('\n'.join(json.dumps(row) for row in rows), encoding='utf-8')
    monkeypatch.setattr(live_trial, 'REPO', tmp_path)
    assert [item[0] for item in live_trial.frames()] == ['0', '1', '2', '3']
    (tmp_path/'0.jpg').write_bytes(b'changed')
    with pytest.raises(AssertionError, match='source changed'):
        live_trial.frames()
