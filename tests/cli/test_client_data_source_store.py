import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != 'darwin', reason='macOS credential adapter model')
def test_client_source_model_without_user_keychain_or_sdk(tmp_path):
    root = Path(__file__).resolve().parents[2]
    binary = tmp_path / 'source-store-check'
    result = subprocess.run(['xcrun', 'swiftc', '-swift-version', '5', '-parse-as-library',
        str(root / 'apple/Sources/Services/ClientDataSourceModels.swift'),
        str(root / 'apple/Sources/Services/ClientDataSourceStore.swift'),
        str(root / 'apple/Sources/Services/ClientExternalSource.swift'),
        str(root / 'apple/Sources/Networking/Models.swift'),
        str(root / 'tests/fixtures/client_data_source_store.swift'), '-o', str(binary)],
        capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    result = subprocess.run([str(binary), str(tmp_path / 'data')], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert 'PASS: client source credentials isolated' in result.stdout
