"""Offline CUDA smoke checks; no photos, pretrained downloads or saved weights."""
import argparse
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sys


def canonical(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def validate_lock(content, installed):
    """Require exact installed versions, including the CUDA wheel build suffix."""
    checked = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        match = re.fullmatch(r'([A-Za-z0-9_.-]+)==([^\s;]+)', line)
        if not match:
            raise ValueError(f'Expected a portable exact package pin: {line}')
        name, expected = canonical(match[1]), match[2]
        actual = installed.get(name)
        if actual != expected:
            raise RuntimeError(f'Lock mismatch: {name}: expected {expected}, installed {actual}')
        checked[name] = actual
    if not checked:
        raise ValueError('Training dependency lock is empty')
    return checked


def tensors(value):
    """Yield tensors from Ultralytics' version-dependent nested model output."""
    import torch
    if isinstance(value, torch.Tensor):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from tensors(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from tensors(item)


def smoke_step(model, images, *, amp=False):
    import torch
    model.cuda().train()
    optimizer = torch.optim.SGD(model.parameters(), lr=0.001)
    optimizer.zero_grad(set_to_none=True)
    scaler = torch.amp.GradScaler('cuda', enabled=amp, init_scale=128.)
    with torch.autocast('cuda', dtype=torch.float16, enabled=amp):
        outputs = list(tensors(model(images)))
        if not outputs:
            raise RuntimeError('YOLO produced no tensor outputs')
        loss = sum(output.float().square().mean() for output in outputs)
    if not torch.isfinite(loss).item():
        raise RuntimeError('Synthetic objective is nonfinite')
    scaler.scale(loss).backward()
    scaler.unscale_(optimizer)
    gradients = [p.grad for p in model.parameters() if p.grad is not None]
    if not gradients or not all(torch.isfinite(g).all().item() for g in gradients):
        raise RuntimeError('Backward pass produced missing or nonfinite gradients')
    changed = next((p for p in model.parameters()
                    if p.grad is not None and torch.count_nonzero(p.grad).item()), None)
    if changed is None:
        raise RuntimeError('No nonzero gradients')
    before = changed.detach().clone()
    scaler.step(optimizer)
    scaler.update()
    torch.cuda.synchronize()
    if torch.equal(before, changed):
        raise RuntimeError('Optimizer did not update a parameter')
    return dict(passed=True, finite_gradients=True, optimizer_updated=True,
                synthetic_objective=float(loss.detach()), amp=amp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--lock', type=Path, default=Path('requirements-training.lock'))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    for key, folder in [('YOLO_CONFIG_DIR', 'ultralytics'), ('TORCH_HOME', 'torch'),
                        ('MPLCONFIGDIR', 'matplotlib')]:
        path = root/'.cache'/folder
        path.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault(key, str(path))
    installed = {canonical(d.metadata['Name']): d.version for d in metadata.distributions()}
    lock = args.lock if args.lock.is_absolute() else root/args.lock
    packages = validate_lock(lock.read_text(encoding='utf-8-sig'), installed)
    import torch
    import torchvision
    import ultralytics
    import onnx
    import onnxruntime
    import psutil
    from ultralytics import YOLO
    print(f'PyTorch {torch.__version__}; torchvision {torchvision.__version__}; Ultralytics {ultralytics.__version__}')
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA unavailable: use the pinned CUDA PyTorch environment and check the NVIDIA driver')
    torch.manual_seed(42)
    torch.cuda.reset_peak_memory_stats()
    gpu = torch.cuda.get_device_properties(0)
    print(f'GPU: {gpu.name}; CUDA runtime: {torch.version.cuda}; capability: {gpu.major}.{gpu.minor}')
    boxes = torch.tensor([[0., 0., 10., 10.], [1., 1., 9., 9.]], device='cuda')
    kept = torchvision.ops.nms(boxes, torch.tensor([0.9, 0.8], device='cuda'), 0.5)
    if kept.tolist() != [0]:
        raise RuntimeError('CUDA NMS returned an unexpected result')
    images = torch.rand(2, 3, 64, 64, device='cuda')
    checks = {'cuda_nms': True}
    checks['detector_fp32'] = smoke_step(YOLO('yolov8n.yaml', verbose=False).model, images)
    checks['detector_fp16_amp'] = smoke_step(YOLO('yolov8n.yaml', verbose=False).model, images, amp=True)
    checks['classifier_fp16_amp'] = smoke_step(YOLO('yolov8n-cls.yaml', verbose=False).model, images, amp=True)
    report = dict(checked_at=datetime.now(timezone.utc).isoformat(), environment_ready=True,
                  dataset_training_started=False, python=sys.version, executable=sys.executable,
                  platform=platform.platform(), gpu_name=gpu.name, gpu_memory_bytes=gpu.total_memory,
                  compute_capability=[gpu.major, gpu.minor], compiled_architectures=torch.cuda.get_arch_list(),
                  cuda_runtime=torch.version.cuda, ram_bytes=psutil.virtual_memory().total,
                  logical_cpus=os.cpu_count(), disk_free_bytes=shutil.disk_usage(root).free,
                  smoke_peak_gpu_allocated_bytes=torch.cuda.max_memory_allocated(), checks=checks,
                  lock_sha256=hashlib.sha256(lock.read_bytes()).hexdigest(), packages=packages,
                  onnx_version=onnx.__version__, onnxruntime_providers=onnxruntime.get_available_providers(),
                  limitations=['Synthetic batch=2 at64px; not a dataset fit or training throughput benchmark',
                               'Dataset review, grouped frozen splits and real-size batch tuning remain pending'])
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
        print(f'Report: {args.report}')
    print('PASS: exact dependency pins, CUDA NMS, detector FP32/AMP and classifier AMP optimizer steps. No dataset training started.')


if __name__ == '__main__':
    main()
