import numpy as np
from PIL import Image

from backend.images import photo_warnings


def subject_on_background(background, low=65, high=160):
    pixels = np.full((600, 600), background, dtype=np.uint8)
    rng = np.random.default_rng(42)
    pixels[150:450, 150:450] = rng.integers(low, high, (300, 300), dtype=np.uint8)
    return Image.fromarray(pixels).convert('RGB')


def test_detailed_lit_subject_is_not_rejected_for_studio_background():
    assert 'underexposed' not in photo_warnings(subject_on_background(0))
    assert 'overexposed' not in photo_warnings(subject_on_background(255))


def test_blank_frames_and_genuinely_dark_subjects_still_fail_quality():
    assert 'underexposed' in photo_warnings(Image.new('RGB', (600, 600), 'black'))
    assert 'overexposed' in photo_warnings(Image.new('RGB', (600, 600), 'white'))
    assert 'underexposed' in photo_warnings(subject_on_background(0, 16, 30))
    assert 'possible_blur_or_low_detail' in photo_warnings(Image.new('RGB', (600, 600), (100, 100, 100)))
