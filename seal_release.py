"""Seal the Windows upgrade payload and verify every member against the manifest."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

from polar_sim import __version__


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def include_public_files(root, bundle):
    """Keep source links usable both in the checkout and at the root of the ZIP."""
    source = bundle / 'source'
    shutil.copy2(root / 'provenance.json', bundle / 'provenance.json')
    guides = [
        'LICENSE', 'README.md', 'README.zh-CN.md', 'DEVELOPMENT.md',
        'DEVELOPMENT.zh-CN.md', 'OPERATIONS.zh-CN.md', 'THIRD_PARTY.md',
        'VALIDATION.md', f'RELEASE-v{__version__}.md',
    ]
    offline = bundle / 'docs'
    offline.mkdir(exist_ok=True)
    for stem in ('API', 'HELP', 'MCP', 'PROGRAMS', 'WAVEFORMS'):
        for lang in ('en', 'zh-CN'):
            name = f'{stem}.{lang}.md'
            guides.append(name)
            shutil.copy2(root / name, offline / name)
    for name in guides:
        shutil.copy2(root / name, source / name)
        text = (root / name).read_text(encoding='utf-8')
        for folder in ('polar_sim/', 'examples/', 'docs/images/'):
            text = text.replace('](' + folder, '](source/' + folder)
        text = text.replace('src="polar_sim/', 'src="source/polar_sim/')
        text = text.replace('](requirements-win312.lock)', '](source/requirements-win312.lock)')
        (bundle / name).write_text(text, encoding='utf-8', newline='\n')
    for name in ('.gitignore', '.gitattributes', 'pytest.ini'):
        shutil.copy2(root / name, source / name)
    gallery = source / 'docs' / 'images'
    gallery.mkdir(parents=True, exist_ok=True)
    for view in ('dashboard', 'programs', 'templates', 'waveform'):
        for lang in ('en', 'zh-CN'):
            name = f'{view}-{lang}.png'
            shutil.copy2(root / 'docs' / 'images' / name, gallery / name)
    for name, digest in json.loads((root / 'provenance.json').read_bytes())['native_kernels'].items():
        kernel = root / 'polar_sim' / name
        if Path(name).name != name or sha(kernel) != digest:
            raise ValueError(f'Native extension mismatch: {name}')
        shutil.copy2(kernel, source / 'polar_sim' / name)


def seal(bundle, reports=()):
    root=Path(__file__).resolve().parent
    include_public_files(root, bundle)
    for name in ['seal_release.py','verify_upgrade_v150.py','verify_web_v150.cjs','verify_concurrency_v150.py','verify_scale_v150.py','verify_release.py','verify_upgrade_v160.py','verify_compact_web_v160.py','verify_compact_web_v160.cjs','verify_compact_scale_v160.py','verify_compact_crash_v160.py','verify_ui_v170.py','verify_ui_v170.cjs','verify_upgrade_v170.py',
                 'verify_ui_v180.py','verify_ui_v180.cjs','verify_upgrade_v180.py','verify_ui.py','verify_workspace.cjs','verify_mcp.py','verify_upgrade.py','benchmark_manager.py']:
        if (root/name).is_file():
            shutil.copy2(root/name,bundle/'source'/name)
    reports = list(reports)
    validation = dict(version=__version__, executable_sha256=sha(bundle/'app/PolarSim.exe'),
                      passed=bool(reports), reports=reports)
    for name in reports:
        if Path(name).name != name or not name.endswith('.json'):
            raise ValueError('Use only reviewed JSON summaries from the source root')
        report = json.loads((root/name).read_text(encoding='utf-8-sig'))
        if report.get('passed') is not True or report.get('version') != __version__:
            raise ValueError('Incomplete release check: '+name)
        if report.get('executable_sha256', validation['executable_sha256']) != validation['executable_sha256']:
            raise ValueError('Acceptance used a different executable: '+name)
        if name == 'v'+__version__.replace('.', '')+'_source_verification.json':
            validation['automated_tests_passed'] = int(report['automated_tests_passed'])
        shutil.copy2(root/name, bundle/name)
    (bundle/'VALIDATION.json').write_text(json.dumps(validation,indent=2)+'\n',encoding='utf-8')
    assert not (bundle/'data').exists()
    manifest={p.relative_to(bundle).as_posix():sha(p) for p in sorted(bundle.rglob('*'))
              if p.is_file() and p.name!='PACKAGE_SHA256.json'}
    (bundle/'PACKAGE_SHA256.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    archive=Path(str(bundle)+'.zip')
    tmp=archive.with_suffix('.zip.tmp')
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name in [*manifest,'PACKAGE_SHA256.json']:
            z.write(bundle/name,bundle.name+'/'+name)
    from polar_sim.update_service import inspect_archive
    inspect_archive(tmp,current='1.7.0')
    tmp.replace(archive)
    archive.with_suffix('.zip.sha256').write_text(sha(archive)+'  '+archive.name+'\n',encoding='ascii')
