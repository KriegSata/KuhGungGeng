import hashlib
import json
import shutil
import subprocess

import pytest

from scripts.check_runtime_assets import asset_path, check, hash_json


def bundle(tmp_path, content=b'weights'):
    (tmp_path/'models').mkdir()
    (tmp_path/'weights.pt').write_bytes(content)
    item=dict(path='weights.pt',bytes=len(content),sha256=hashlib.sha256(content).hexdigest())
    manifest=dict(assets={'test':item},profiles={'current':dict(assets=['test'])})
    (tmp_path/'models/runtime-assets.json').write_text(json.dumps(manifest))
    return manifest


def test_bundle_checks_all_content_and_catches_missing_truncated_or_lfs_pointer(tmp_path):
    bundle(tmp_path)
    assert check(tmp_path)['assets']==['test']
    (tmp_path/'weights.pt').write_bytes(b'changed')
    with pytest.raises(ValueError,match='Wrong or incomplete'):
        check(tmp_path)
    (tmp_path/'weights.pt').write_bytes(b'version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 10\n')
    with pytest.raises(ValueError,match='only an LFS pointer'):
        check(tmp_path)
    (tmp_path/'weights.pt').unlink()
    with pytest.raises(ValueError,match='Missing'):
        check(tmp_path)


def test_manifest_cannot_escape_checkout_and_json_ignores_platform_line_endings(tmp_path):
    with pytest.raises(ValueError,match='inside checkout'):
        asset_path(tmp_path,'../outside.pt')
    assert hash_json(b'{\r\n "a": 1\r\n}')==hash_json(b'{\n "a": 1\n}')
    assert hash_json(b'{"a":1}')!=hash_json(b'{"a":2}')


def test_git_index_must_contain_the_same_weights_as_the_working_file(tmp_path):
    bundle(tmp_path)
    git=shutil.which('git') or 'C:/Program Files/Git/cmd/git.exe'
    subprocess.run([git,'init','-q',str(tmp_path)],check=True)
    (tmp_path/'weights.pt').write_bytes(b'older')
    subprocess.run([git,'-C',str(tmp_path),'add','weights.pt'],check=True)
    (tmp_path/'weights.pt').write_bytes(b'weights')
    with pytest.raises(ValueError,match='Git index has different content'):
        check(tmp_path,git_index=True)
    subprocess.run([git,'-C',str(tmp_path),'add','weights.pt'],check=True)
    assert check(tmp_path,git_index=True)['git_index_checked'] is True
