"""Versioned, hashed ZIP staging outside user data; detached safe upgrade helper."""
import hashlib,json,os,re,shutil,stat,subprocess,sys,uuid,zipfile
from pathlib import Path,PurePosixPath
from . import __version__

def version(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d+\.\d+\.\d+',value):raise ValueError('版本号须为 major.minor.patch')
    return tuple(map(int,value.split('.')))

def install_root():
    return Path(sys.executable).resolve().parent.parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent

def inspect_archive(path,current=__version__):
    with zipfile.ZipFile(path) as z:
        names=z.namelist();seen=set()
        if not names or len(names)>10000:raise ValueError('更新包文件数量无效')
        roots=set()
        for info in z.infolist():
            name=info.filename;parts=PurePosixPath(name).parts
            if '\\' in name or ':' in name or not parts or name.startswith('/') or any(p in ('..','.') or p.endswith((' ','.')) for p in parts):raise ValueError('更新包路径不安全')
            if name.casefold() in seen or stat.S_ISLNK(info.external_attr>>16):raise ValueError('更新包路径重复或包含链接')
            seen.add(name.casefold());roots.add(parts[0])
            if len(parts)<2 or parts[1].casefold() in ('data','portable.json','installation.log','updates','versions'):raise ValueError('更新包不能包含用户数据或安装配置')
        if len(roots)!=1:raise ValueError('更新包须有单个完整便携目录')
        root=roots.pop()
        if not re.fullmatch(r'PolarSim(?:-v\d+\.\d+\.\d+)?-Portable-Windows-x64',root):raise ValueError('更新包类型不匹配')
        prefix=root+'/'
        meta=json.loads(z.read(prefix+'VERSION.json'))
        if meta.get('app')!='polar-simulation-manager' or version(meta.get('version'))<=version(current):raise ValueError('请选择比当前 '+current+' 更新的版本')
        manifest=json.loads(z.read(prefix+'PACKAGE_SHA256.json'))
        actual={n[len(prefix):] for n in names if not n.endswith('/') and n!=prefix+'PACKAGE_SHA256.json'}
        if set(manifest)!=actual:raise ValueError('更新包与 SHA-256 清单不一致')
        if sum(i.file_size for i in z.infolist())>4*1024**3:raise ValueError('更新包解压体积过大')
        for name,digest in manifest.items():
            h=hashlib.sha256()
            with z.open(prefix+name) as f:
                for data in iter(lambda:f.read(1024*1024),b''):h.update(data)
            if h.hexdigest()!=digest:raise ValueError('更新包文件损坏：'+name)
        for needed in ['app/PolarSim.exe','Install.ps1','SafeStart.ps1','SafeStop.ps1']:
            if needed not in manifest:raise ValueError('缺少更新入口 '+needed)
        return dict(version=meta['version'],current_version=current,files=len(manifest),root=root)

def launch_update(root,archive):
    if os.name!='nt' or not getattr(sys,'frozen',False):raise ValueError('自动更新仅支持 Windows 便携版；源码环境请使用构建后的完整 ZIP')
    root=Path(root).resolve();archive=Path(archive).resolve()
    if not archive.is_relative_to(root/'updates'):raise ValueError('更新包必须来自已校验的上传目录')
    # The installer drains the old service first. The new payload installer handles
    # versioned folders, even when the currently running 1.0.0 installer does not.
    with zipfile.ZipFile(archive) as z:
        entry=next(n for n in z.namelist() if n.endswith('/Install.ps1'))
        script=root/'updates'/('install_'+uuid.uuid4().hex+'.ps1');script.write_bytes(z.read(entry))
    helper=root/'updates'/('update_'+uuid.uuid4().hex+'.ps1')
    def quote(path):return "'"+str(path).replace("'","''")+"'"
    helper.write_text("$ErrorActionPreference='Stop'\n& "+quote(script)+" -UpgradeZip "+quote(archive)+" -TargetDirectory "+quote(root)+"\nexit $LASTEXITCODE\n",encoding='utf-8-sig')
    logs=root/'updates'/('update_'+uuid.uuid4().hex+'.log')
    powershell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    with logs.open('wb') as stream:
        # Windows PowerShell requires CREATE_NO_WINDOW rather than DETACHED_PROCESS
        # to initialize reliably. The service already runs independently of its starter.
        child=subprocess.Popen([str(powershell),'-NoLogo','-NoProfile','-ExecutionPolicy','Bypass','-File',str(helper)],cwd=root,stdin=subprocess.DEVNULL,stdout=stream,stderr=stream,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW)
    return dict(started=True,pid=child.pid,log=str(logs))
