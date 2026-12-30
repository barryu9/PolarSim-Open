# Developing PolarSim

**English** · [简体中文](DEVELOPMENT.zh-CN.md) · [Home](README.md)

## Set up an isolated checkout

Use **Windows x64** with **64-bit CPython 3.12**. Keep the checkout under a short local path. The pinned `.pyd` files are CPython 3.12 Windows extensions. A C++ compiler is only needed to rebuild them.

Run these PowerShell commands at the repository root. The lock file includes the server, numerical libraries, test dependencies and PyInstaller.

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -c "import struct, sys; assert sys.version_info[:2] == (3,12) and struct.calcsize('P') == 8"
& $python -m pip install -r requirements-win312.lock
& $python -m pip check
& $python verify_baseline.py
& $python launcher.py --self-test
& $python launcher.py --host 127.0.0.1 --port 8799 --data .dev-data
```

Use [the development instance](http://127.0.0.1:8799/) and the one-time setup token in `.dev-data/first_login.json`. Keep data, tokens, backups, user programs and local configuration out of Git. Never point development or verification commands at a live data directory. Stop the development instance before rebuilding.

## Where to make changes

| Area | Files and checks |
| --- | --- |
| UI and guides | `polar_sim/static/` and the bilingual `HELP`, `API`, `MCP`, `PROGRAMS` and `WAVEFORMS` Markdown files. Regenerate with `& $python generate_docs.py` and review the generated changes. |
| Agent extensions | Start with [MCP](MCP.en.md), the [program contract](PROGRAMS.en.md), [waveforms](WAVEFORMS.en.md) and the [five examples](examples/programs). Use only reviewed code for local compatibility testing. |
| Numerical behavior | [Provenance](provenance.json), `polar_sim/native/` and the versioned sampler sources. Preserve the former sampler and its byte identity when introducing a different stream. |
| Distribution | `install/`, `package_installers.py`, `build_release.py` and `seal_release.py`. Test a new package in a disposable, empty installation. |

## Check a change

The JavaScript tests use Node.js with a built-in WebSocket client. Node 24 and a standard Windows installation of Chrome or Edge were used for UI verification. No npm install is needed.

```powershell
& $python run_tests.py --tb=short
node tests/test_frontend.cjs
node tests/test_plotting.cjs
& $python verify_mcp.py --source
& $python verify_ui.py --source
```

The MCP and browser checks launch isolated local services, create temporary accounts and test fixtures, and exercise the application over real transports. MCP validation executes the bundled sample programs. Run these checks in a trusted checkout. Results and screenshots use a version prefix such as `v311_`.

For performance tests, run `& $python benchmark_links.py --repeats 5` and `& $python benchmark_programs.py` on an otherwise idle machine. Use identical hardware, process settings, batch sizes and energy conventions when comparing results. The historical `benchmark_manager.py` needs a separate older Git reference that is outside this snapshot.

## Numerical compatibility

`verify_baseline.py` compares 13 SHA-256 digests with `provenance.json`. The supplied extensions are the release baseline. A local rebuild can have another binary identity, even from unchanged sources. To examine compiler changes, use a separate, disposable checkout with MSVC C++17 build tools and the Windows SDK.

```powershell
& $python setup_native.py build_ext --inplace --force
& $python setup_extended.py build_ext --inplace --force
& $python setup_metrics.py build_ext --inplace --force
& $python setup_diagnostics.py build_ext --inplace --force
```

Keep the original binaries, code definitions, trusted program versions, seeds and committed samples for historical work. Do not update a stored fingerprint just to pass a resume check. Validate a new kernel with synthetic data, partial batches and a crash/restart comparison before assigning it a separate identity.

## Build and verify a portable ZIP

Use a clean, dedicated build checkout. This workflow writes to `.freeze/` and `release/`. Keep published artifacts elsewhere. A build first produces an unverified candidate. Run all checks before sealing it with its reports.

```powershell
& $python verify_baseline.py
& $python build_release.py
& $python verify_release.py
& $python verify_ui.py
& $python verify_mcp.py
& $python -c "from pathlib import Path; from seal_release import seal; seal(Path('release/PolarSim-v3.1.1-Portable-Windows-x64'), ['v311_release_verification.json','v311_ui_verification.json','v311_mcp_verification.json'])"
Get-FileHash -Algorithm SHA256 -LiteralPath '.\release\PolarSim-v3.1.1-Portable-Windows-x64.zip'
```

The ZIP contains a file manifest and `VALIDATION.json`. Check the separate SHA-256 file, extract into a fresh folder and test `Install.cmd`. For upgrade testing only, put an authentic earlier portable ZIP and its available checksum alongside the new ZIP in `release/` and run `& $python verify_upgrade.py --from-version 3.1.0`. Historical releases are separate inputs. See [v3.1.1 validation](VALIDATION.md) for what was checked.

When reporting issues, include the version, program identities, a minimal synthetic configuration and expected versus observed behavior. Remove access tokens, setup files, personal identifiers, private paths and research data.
