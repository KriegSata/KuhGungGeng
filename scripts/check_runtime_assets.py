"""Verify portable runtime weights, including staged Git/LFS contents, without downloading."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'models/runtime-assets.json'


def hash_file(path, mode='binary'):
    if mode == 'json-canonical':
        return hash_json(path.read_bytes())
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return digest


def hash_json(content):
    value=json.loads(content.decode('utf-8-sig'))
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def asset_path(root, relative):
    path = (root/relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError('Asset path must stay inside checkout')
    return path


def check(root=ROOT, profile='all', git_index=False):
    manifest = json.loads((root/MANIFEST).read_text(encoding='utf-8'))
    selected = manifest['assets'] if profile == 'all' else {
        name:manifest['assets'][name] for name in manifest['profiles'][profile]['assets']}
    git = shutil.which('git') or 'C:/Program Files/Git/cmd/git.exe'
    checked = []
    for name, item in selected.items():
        path = asset_path(root, item['path'])
        if not path.is_file():
            raise ValueError(f"Missing {item['path']}; pull the model files before running offline")
        with path.open('rb') as file:
            if file.read(100).startswith(b'version https://git-lfs.github.com/spec/v1'):
                raise ValueError(f"{item['path']} is only an LFS pointer; run git lfs install and git lfs pull online first")
        mode=item.get('hash_mode','binary')
        if ((mode=='binary' and path.stat().st_size != item['bytes']) or hash_file(path,mode) != item['sha256']):
            raise ValueError(f"Wrong or incomplete asset: {item['path']}")
        if git_index:
            tracked = subprocess.run([git, '-C', str(root), 'ls-files', '--error-unmatch', '--', item['path']],
                                     capture_output=True)
            if tracked.returncode:
                raise ValueError(f"Not included in the Git index: {item['path']}; git add this file before pushing")
            if mode=='json-canonical':
                content=subprocess.check_output([git,'-C',str(root),'show',':'+item['path']])
                if hash_json(content)!=item['sha256']:
                    raise ValueError(f"Git index has different JSON content for {item['path']}")
                checked.append(name)
                continue
            process = subprocess.Popen([git, '-C', str(root), 'show', ':'+item['path']], stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE)
            head = process.stdout.read(1024)
            sha = hashlib.sha256(head)
            size = len(head)
            for block in iter(lambda: process.stdout.read(1024*1024), b''):
                sha.update(block);size += len(block)
            error = process.stderr.read()
            if process.wait():
                raise ValueError(f"Cannot read staged asset {item['path']}: {error.decode(errors='replace')}")
            if head.startswith(b'version https://git-lfs.github.com/spec/v1'):
                pointer = head.decode().splitlines()
                valid = f"oid sha256:{item['sha256']}" in pointer and f"size {item['bytes']}" in pointer
            else:
                valid = size == item['bytes'] and sha.hexdigest() == item['sha256']
            if not valid:
                raise ValueError(f"Git index has different content for {item['path']}; stage the matching asset")
        checked.append(name)
    return dict(profile=profile, assets=checked, total_bytes=sum(r['bytes'] for r in selected.values()),
                git_index_checked=git_index, download_attempted=False)


def load_profiles(root, profile):
    # No public sockets/DNS during model imports, loading or synthetic forwards.
    sys.path.insert(0, str(root))
    from scripts.live_trial_server import allow_loopback
    sys.addaudithook(allow_loopback)
    import os
    os.environ['YOLO_OFFLINE']='true';os.environ['YOLO_AUTOINSTALL']='false'
    os.environ['YOLO_CONFIG_DIR']=str(root/'.cache/model-check')
    from ultralytics import settings
    settings.update({'sync':False})
    from PIL import Image
    from backend.classifier import ExperimentalClassifier
    from backend.classifier_catalog import CLASSES
    from backend.crab_guard import LocalCrabDetector
    from backend.crab_verifier import CrabVerifier
    manifest=json.loads((root/MANIFEST).read_text(encoding='utf-8'))
    profiles=manifest['profiles'] if profile=='all' else {profile:manifest['profiles'][profile]}
    image=Image.new('RGB',(224,224),(114,114,114))
    outcomes={}
    for name, config in profiles.items():
        classifier_path=root/manifest['assets'][config['classifier']]['path']
        if config.get('detector'):
            detector_path=root/manifest['assets'][config['detector']]['path']
            classifier=ExperimentalClassifier(str(classifier_path),set(CLASSES),detector_checkpoint=str(detector_path))
        else:
            config_path=root/'crab-annotator/config.json'
            detector=LocalCrabDetector(json.loads(config_path.read_text(encoding='utf-8')),config_path)
            detector.device='cpu'
            classifier=ExperimentalClassifier(str(classifier_path),set(CLASSES),detector=detector)
        vector=classifier.classify_batch([image],device='cpu')[0]
        if len(vector)!=8 or abs(sum(vector)-1)>1e-4:
            raise ValueError('Invalid species model forward')
        # A synthetic forward proves execution only; no species/accuracy assertion.
        classifier.detector.predict(source=image,imgsz=160,device='cpu',conf=.6,verbose=False)
        outcomes[name]=dict(classifier_classes=classifier.labels,synthetic_forward=True,accuracy_evaluated=False)
    if profile=='all':
        verifier=CrabVerifier(str(root/manifest['assets']['binary_verifier']['path']),.5729107327098846)
        verifier(image)
        outcomes['optional_binary_verifier']=dict(synthetic_forward=True,enabled_by_default=False)
    return outcomes


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=['all','current','reviewed'],default='all')
    parser.add_argument('--git-index',action='store_true')
    parser.add_argument('--load',action='store_true')
    args=parser.parse_args()
    try:
        result=check(profile=args.profile,git_index=args.git_index)
        if args.load:
            result['offline_cpu_load']=load_profiles(ROOT,args.profile)
        print(json.dumps(result,indent=2))
    except (ValueError,FileNotFoundError) as error:
        parser.exit(1,f'{error}\n')
