"""Compare the checked-out kernels, frozen samplers and C++ sources to provenance.json."""
from hashlib import sha256
import json
from pathlib import Path
import sys

from polar_sim import __version__

ROOT = Path(__file__).resolve().parent


def main():
    manifest = json.loads((ROOT / 'provenance.json').read_bytes())
    expected = {Path('polar_sim') / name: digest
                for name, digest in manifest['native_kernels'].items()}
    channels = manifest['channels']
    expected.update({
        Path('polar_sim/fading_v1.py'): channels['legacy_sampler_sha256'],
        Path('polar_sim/fading_v2.py'): channels['sampler_sha256'],
        Path('polar_sim/native/scl_metrics_cpp.cpp'): manifest['metrics_source_sha256'],
        Path('polar_sim/native/scl_diagnostics_cpp.cpp'): manifest['diagnostics_source_sha256'],
    })
    for name in ('signal_chain_v1.py', 'signal_codec_v1.py', 'waveform_v1.py'):
        expected[Path('polar_sim') / name] = manifest['iq_chain_v1']['source_sha256'][name]
    for name in ('reference_v1.py', 'linear_codes.py'):
        expected[Path('polar_sim') / name] = manifest['reference_llr_v1']['source_sha256'][name]
    failures = []
    if manifest['version'] != __version__:
        failures.append(f"version mismatch: {manifest['version']} vs {__version__}")
    for name, digest in expected.items():
        path = ROOT / name
        if not path.is_file():
            failures.append(f'missing: {name}')
        elif sha256(path.read_bytes()).hexdigest() != digest:
            failures.append(f'SHA-256 mismatch: {name}')
    if failures:
        print('\n'.join(failures), file=sys.stderr)
        return 1
    print(f'PolarSim {__version__}: {len(expected)} provenance hashes match.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
