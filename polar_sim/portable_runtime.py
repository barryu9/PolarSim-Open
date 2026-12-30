"""Local service controls: PID/create-time verification and graceful chunk draining."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import webbrowser
import httpx
import psutil

def run(root,action,no_browser=False,timeout=1800):
    root=Path(root).resolve();data=root/'data';control=data/'local_control.json'
    exe=Path(sys.executable).resolve()
    cfg=json.loads((root/'portable.json').read_text(encoding='utf-8-sig')) if (root/'portable.json').exists() else dict(port=8787,host='127.0.0.1')
    port=cfg['port'];host=cfg['host']
    if type(port)!=int or not 1024<=port<=65535 or host not in ('127.0.0.1','0.0.0.0'):raise ValueError('portable.json 的 port / host 无效')
    process=None;identity=None
    if control.exists():
        identity=json.loads(control.read_text(encoding='utf-8'))
        try:
            candidate=psutil.Process(identity['pid'])
            same=abs(candidate.create_time()-identity['created'])<.01
            if same:
                if Path(candidate.exe()).resolve()!=exe or Path(identity['data_directory']).resolve()!=data:raise ValueError('进程身份不匹配，拒绝控制其他程序')
                process=candidate
        except psutil.NoSuchProcess:pass
    if action=='stop':
        if process is None:print('服务已退出。',flush=True);return
        print('等待在途批次及 chunks 提交，完成后安全退出…',flush=True)
        httpx.post(f"http://127.0.0.1:{identity['port']}/api/local/stop",headers={'x-local-token':identity['token']},timeout=httpx.Timeout(timeout,connect=15)).raise_for_status()
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            try:
                if not process.is_running() or abs(process.create_time()-identity['created'])>.01:break
            except psutil.NoSuchProcess:break
            time.sleep(.3)
        else:raise ValueError('批次仍在执行，未强制结束；请稍后再次安全退出。')
        print('安全退出完成，可以备份整个 data 文件夹。',flush=True);return
    if process:
        print(f"服务已运行：http://127.0.0.1:{identity['port']}/",flush=True)
        if not no_browser:webbrowser.open(f"http://127.0.0.1:{identity['port']}/")
        return
    command=[str(exe)] if getattr(sys,'frozen',False) else [str(exe),str(root/'launcher.py')]
    print('检查配置与采样快照；网页启动后，待续跑任务在后台增量核验…',flush=True)
    subprocess.run(command+['--check-structure','--data',str(data)],check=True)
    # Bind probe rejects another application on this port before launching.
    import socket
    with socket.socket() as probe:
        if os.name=='nt':probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        probe.bind((host,port))
    logs=data/'logs';logs.mkdir(parents=True,exist_ok=True)
    stamp=time.strftime('%Y%m%d_%H%M%S')+'_'+str(time.time_ns()%1000000)
    with (logs/(stamp+'.stdout.log')).open('ab') as stdout,(logs/(stamp+'.stderr.log')).open('ab') as stderr:
        child=subprocess.Popen(command+['--data',str(data),'--port',str(port),'--host',host],cwd=root,stdin=subprocess.DEVNULL,stdout=stdout,stderr=stderr,
            creationflags=(subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP) if os.name=='nt' else 0,start_new_session=os.name!='nt')
    until=time.monotonic()+60
    while time.monotonic()<until:
        if child.poll() is not None:raise ValueError('启动失败，请查看 data/logs')
        try:
            r=httpx.get(f'http://127.0.0.1:{port}/api/health',timeout=1)
            live=json.loads(control.read_text(encoding='utf-8')) if control.exists() else {}
            if r.is_success and r.json()['app']=='polar-simulation-manager' and live.get('pid')==child.pid:break
        except (httpx.HTTPError,ValueError,KeyError):pass
        time.sleep(.3)
    else:raise ValueError('服务未及时就绪，进程保留；请查看 data/logs 或运行 SafeStop.cmd')
    print(f'安全启动完成：http://127.0.0.1:{port}/\n初始化码在 data/first_login.json；关闭本窗口不会中断仿真。',flush=True)
    if not no_browser:webbrowser.open(f'http://127.0.0.1:{port}/')
