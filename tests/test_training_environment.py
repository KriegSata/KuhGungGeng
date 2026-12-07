import pytest

from scripts.check_training import validate_lock


def test_cuda_build_and_normalized_distribution_names_match_exact_pins():
    assert validate_lock('# locked\ntorch==2.7.1+cu128\nML_DTypes==0.7.0\n',
                         {'torch':'2.7.1+cu128','ml-dtypes':'0.7.0'}) == {
                             'torch':'2.7.1+cu128','ml-dtypes':'0.7.0'}


@pytest.mark.parametrize('actual', ['2.7.1+cpu', '2.7.1', None])
def test_cpu_build_or_missing_package_cannot_pass_cuda_lock(actual):
    with pytest.raises(RuntimeError, match='Lock mismatch'):
        validate_lock('torch==2.7.1+cu128', {'torch':actual})


@pytest.mark.parametrize('content', ['', 'torch>=2', 'torch @ file:///local.whl'])
def test_empty_unpinned_or_machine_local_lock_is_rejected(content):
    with pytest.raises(ValueError):
        validate_lock(content, {})
