"""Freeze a self-contained Windows release; source reproducibility remains included."""
import json
import importlib.metadata
from pathlib import Path
import shutil
import subprocess
import sys
from package_installers import copy_installers
from polar_sim import __version__

ROOT=Path(__file__).resolve().parent
DIST=ROOT/'release'
if sys.platform!='win32':raise SystemExit('Build the Windows release on Windows x64')
command=[sys.executable,'-m','PyInstaller','--clean','--noconfirm','--onedir','--name','PolarSim',
    '--distpath',str(ROOT/'.freeze/dist'),'--workpath',str(ROOT/'.freeze/build'),'--specpath',str(ROOT/'.freeze'),
    '--paths',str(ROOT),'--add-data',str(ROOT/'polar_sim/static')+';polar_sim/static',
    '--add-data',str(ROOT/'polar_sim/nr_reliability.json')+';polar_sim',
    '--add-data',str(ROOT/'polar_sim/fading_v1.py')+';polar_sim',
    '--add-data',str(ROOT/'polar_sim/fading_v2.py')+';polar_sim',
    '--add-data',str(ROOT/'polar_sim/linear_codes.py')+';polar_sim',
    '--add-data',str(ROOT/'polar_sim/signal_chain_v1.py')+';polar_sim',
    '--add-data',str(ROOT/'polar_sim/reference_v1.py')+';polar_sim',
    '--add-data',str(ROOT/'polar_sim/signal_codec_v1.py')+';polar_sim',
    '--add-data',str(ROOT/'polar_sim/waveform_v1.py')+';polar_sim',
    '--hidden-import','uvicorn.protocols.http.h11_impl','--hidden-import','uvicorn.loops.asyncio',
    '--hidden-import','uvicorn.lifespan.on','--hidden-import','uvicorn.logging',
    '--collect-binaries','numpy','--collect-binaries','scipy',str(ROOT/'launcher.py')]
bundle=DIST/f'PolarSim-v{__version__}-Portable-Windows-x64'
if bundle.exists() or Path(str(bundle)+'.zip').exists():
    raise SystemExit('Use a clean build directory to preserve existing releases.')
subprocess.run(command,cwd=ROOT,check=True)
bundle.mkdir(parents=True)
(bundle/'VERSION.json').write_text(json.dumps(dict(app='polar-simulation-manager',version=__version__,schema_version=1,compatible_from='1.0.0'),indent=2)+'\n',encoding='utf-8')
shutil.copytree(ROOT/'.freeze/dist/PolarSim',bundle/'app',dirs_exist_ok=True)
# This release starts with an empty catalog. Remove a stale prior-build seed file.
(bundle/'app/_internal/polar_sim/default_codes.json').unlink(missing_ok=True)
copy_installers(bundle)
license_root=bundle/'licenses'
documentation=bundle/'docs'
documentation.mkdir(exist_ok=True)
for name in ['code.schema.json','openapi.json','api.html','help.html','api.en.html','help.en.html','programs.html','programs.en.html','waveforms.html','waveforms.en.html','mcp.html','mcp.en.html','doc-theme.css','guide.js','guide-index.js','guide-index.en.js']:
    shutil.copy2(ROOT/'polar_sim/static'/name,documentation/name)
    if name.endswith('.html'):
        # Copies in docs must work with file://, even when the app is stopped.
        path=documentation/name
        html=path.read_text(encoding='utf8')
        links={'/api/docs':'api','/api/programs/contract':'programs','/api/signals/contract':'waveforms','/api/mcp/guide':'mcp','/help':'help'}
        for url,target in links.items():
            for suffix,lang in (('?lang=en','.en'),('?lang=zh-CN',''),('','')):
                html=html.replace(f'href="{url}{suffix}"',f'href="{target}{lang}.html"')
        html=html.replace('href="/style.css"','href="style.css"').replace('href="/doc-theme.css"','href="doc-theme.css"')
        html=html.replace('src="/api/guide-index','src="guide-index').replace('src="/guide.js"','src="guide.js"')
        home='help.en.html' if name.endswith('.en.html') else 'help.html'
        html=html.replace('href="/"',f'href="{home}"').replace('← Back to PolarSim','← User guide').replace('← 返回管理器','← 使用帮助')
        path.write_text(html,encoding='utf8')
shutil.copy2(ROOT/'polar_sim/static/style.css',documentation/'style.css')
for distribution in importlib.metadata.distributions():
    if distribution.metadata['Name'].lower() in ('pip','setuptools','wheel','pytest'):
        continue
    for entry in distribution.files or []:
        parts=Path(str(entry)).parts
        if '__pycache__' in parts or Path(str(entry)).suffix.lower() in {'.pyc', '.pyo'}:
            continue
        if '..' not in parts and any(x in str(entry).lower() for x in ('license','copying','notice')):
            original=Path(distribution.locate_file(entry))
            if original.is_file():
                target=license_root/distribution.metadata['Name']/Path(str(entry))
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(original,target)
python_license=Path(sys.base_prefix)/'LICENSE.txt'
if python_license.exists():
    license_root.mkdir(exist_ok=True)
    shutil.copy2(python_license,license_root/'Python-LICENSE.txt')
# Download the Microsoft runtime separately if the host needs it.
source=bundle/'source'
source.mkdir(exist_ok=True)
shutil.copytree(ROOT/'polar_sim',source/'polar_sim',dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyd','legacy_sqlite_store.py','default_codes.json'))
(source/'polar_sim/default_codes.json').unlink(missing_ok=True)
for name in ['launcher.py','setup_native.py','setup_extended.py','setup_metrics.py','create_metrics_source.py','setup_diagnostics.py','create_diagnostics_source.py','requirements.txt','requirements-build.txt','verify_release.py','generate_docs.py','run_tests.py','package_installers.py','build_release.py','provenance.json']:
    shutil.copy2(ROOT/name,source/name)
copy_installers(source/'install')
shutil.copytree(ROOT/'examples/programs', source/'examples/programs',dirs_exist_ok=True,
                ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
test_folder=source/'tests'
test_folder.mkdir(exist_ok=True)
from run_tests import SUITE
for name in [*SUITE,'legacy_chunks.py','test_plotting.cjs','test_frontend.cjs']:
    shutil.copy2(ROOT/'tests'/name,test_folder/name)
fixture='Spec_n256_k128_d24_f32_a16_A10161_s0_i4_Z_2G.txt'
(test_folder/'fixtures').mkdir(exist_ok=True)
shutil.copy2(ROOT/'tests'/'fixtures'/fixture,test_folder/'fixtures'/fixture)
for name in ['requirements-win312.lock','verify_baseline.py','benchmark_channels.py',
             'benchmark_doppler.py','benchmark_scl_diagnostics.py','benchmark_startup.py','benchmark_programs.py','benchmark_links.py']:
    shutil.copy2(ROOT/name,source/name)
archive=DIST/f'PolarSim-v{__version__}-Portable-Windows-x64.zip'
from seal_release import seal
seal(bundle)
print(json.dumps(dict(archive=str(archive),bytes=archive.stat().st_size,portable_executable=str(bundle/'app/PolarSim.exe'))))
