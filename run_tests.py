"""Maintained portable-release suite (legacy SQLite prototype tests are separate)."""
import sys
from pathlib import Path
import pytest

SUITE = ['test_dev_core.py','test_science.py','test_dev_storage.py','test_installer.py',
    'test_workspace_features.py','test_plot_export.py','test_portable_features.py',
    'test_v110.py','test_scl_diagnostics.py','test_startup_verification.py',
    'test_ebch.py','test_channels.py','test_doppler.py','test_segments.py','test_frontend_v180.py','test_programs.py','test_frame_archive.py','test_accounts.py','test_library.py','test_measurements.py','test_comparisons.py','test_signals.py','test_templates.py','test_program_lifecycle.py','test_agent_api.py','test_mcp.py','test_links.py','test_guides.py']
SUITE.extend(p.name for p in sorted((Path(__file__).resolve().parent/'tests').glob('test_*v150*.py')))
SUITE.extend(p.name for p in sorted((Path(__file__).resolve().parent/'tests').glob('test_*v160*.py')))

if __name__ == '__main__':
    raise SystemExit(pytest.main(['-q', *['tests/' + name for name in SUITE], *sys.argv[1:]]))
