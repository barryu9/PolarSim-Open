"""Actual CMD/PowerShell portable entrypoints in isolated fixtures."""
import os
from pathlib import Path
import subprocess
import sys
import pytest
from package_installers import copy_installers
pytestmark=pytest.mark.skipif(sys.platform!='win32',reason='Windows entrypoints')
PS=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'

def package(tmp_path,complete=True):
    p=tmp_path/'中文 portable with spaces';copy_installers(p)
    if complete:(p/'app').mkdir();(p/'app/PolarSim.exe').write_bytes(b'dry run only')
    return p

def cmd(p,*args):
    env=dict(os.environ,TEMP=str(p),POLARSIM_INSTALL_NO_PAUSE='1')
    command='""'+str(p/'Install.cmd')+'" '+subprocess.list2cmdline(args)+'"'
    r=subprocess.run('"'+os.environ['ComSpec']+'" /d /s /c '+command,env=env,input=b'\r\n',stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=30)
    return r.returncode,r.stdout.decode('utf-8',errors='replace')

def test_encodings_and_powershell_parser(tmp_path):
    p=package(tmp_path)
    for f in p.iterdir():
        if f.suffix not in ('.cmd','.ps1'):continue
        b=f.read_bytes();assert b'\n' not in b.replace(b'\r\n',b'')
        if f.suffix=='.cmd':b.decode('ascii');assert not b.startswith(b'\xef\xbb\xbf')
        else:assert b.startswith(b'\xef\xbb\xbf')
    script=p/'parser.ps1'
    script.write_text("$ErrorActionPreference='Stop'\nforeach($f in (Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.ps1')){$t=$null;$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile($f.FullName,[ref]$t,[ref]$e);if($e.Count){throw ($f.FullName+':'+($e|ForEach-Object{$_.Message}|Out-String))}}\nWrite-Host 'PARSED'",encoding='utf-8-sig')
    r=subprocess.run([str(PS),'-NoProfile','-File',str(script)],capture_output=True,timeout=30)
    assert r.returncode==0,r.stdout+r.stderr

def test_actual_cmd_portable_dry_run(tmp_path):
    p=package(tmp_path);rc,out=cmd(p,'-DryRun','-Port','8877','-ListenAddress','0.0.0.0')
    assert rc==0 and '8877' in out and '0.0.0.0' in out,out
    assert 'Installer finished successfully' in out and 'data' in out
    assert not (p/'data').exists() and not (p/'portable.json').exists()
    assert (p/'installation.log').exists()

def test_missing_executable_is_visible(tmp_path):
    p=package(tmp_path,False);rc,out=cmd(p,'-DryRun')
    assert rc==1 and 'Installation FAILED' in out and 'PolarSim.exe' in out,out

def test_missing_script_is_visible(tmp_path):
    p=package(tmp_path);(p/'Install.ps1').unlink();rc,out=cmd(p)
    assert rc==1 and 'Install.ps1 is missing' in out,out

def test_safe_stop_no_service_is_successful(tmp_path):
    p=package(tmp_path)
    r=subprocess.run([str(PS),'-NoProfile','-File',str(p/'SafeStop.ps1')],capture_output=True,timeout=30)
    assert r.returncode==0,r.stdout+r.stderr

def test_safe_stop_refuses_foreign_process(tmp_path):
    import psutil,json
    p=package(tmp_path);(p/'data').mkdir()
    (p/'data/local_control.json').write_text(json.dumps(dict(pid=os.getpid(),created=psutil.Process().create_time(),token='dummy',port=8787,data_directory=str(p/'data'))),encoding='utf-8')
    r=subprocess.run([str(PS),'-NoProfile','-File',str(p/'SafeStop.ps1')],capture_output=True,timeout=30)
    assert r.returncode==1 and psutil.pid_exists(os.getpid())
