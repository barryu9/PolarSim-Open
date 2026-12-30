"""Executable entry point; freeze_support MUST precede application imports."""
import multiprocessing
import os

if __name__ == '__main__':
    multiprocessing.freeze_support()
    os.environ['OPENBLAS_NUM_THREADS'] = '1'
    os.environ['MKL_NUM_THREADS'] = '1'
    os.environ['OMP_NUM_THREADS'] = '1'
    import argparse
    import json
    from polar_sim.file_paths import StoragePath as Path
    import sys
    for output in (sys.stdout, sys.stderr):
        if output is not None and hasattr(output, 'reconfigure'):
            output.reconfigure(encoding='utf-8')

    parser = argparse.ArgumentParser(description='Polar 仿真序列管理器')
    from polar_sim import __version__
    parser.add_argument('--version',action='version',version=__version__)
    portable_root=Path(sys.executable).resolve().parent.parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
    parser.add_argument('--data', type=Path, default=portable_root/'data')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--check-data',action='store_true')
    parser.add_argument('--check-structure',action='store_true')
    parser.add_argument('--portable-start',action='store_true')
    parser.add_argument('--portable-stop',action='store_true')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--stop-timeout',type=int,default=1800)
    parser.add_argument('--program-import',type=Path,help='Import a trusted local program ZIP or directory after compatibility tests')
    parser.add_argument('--program-probe',nargs=3,help=argparse.SUPPRESS)
    parser.add_argument('--mcp',action='store_true',help='Run the PolarSim MCP stdio server')
    parser.add_argument('--server-url',help='Local manager URL or a trusted HTTPS origin for --mcp')
    parser.add_argument('--allow-local-programs',action='store_true',help='Permit trusted local MCP program testing and installation')
    args = parser.parse_args()
    if args.mcp:
        from polar_sim.mcp_server import serve
        try:
            serve(portable_root,args)
        except (ValueError,OSError) as exc:
            print(str(exc),file=sys.stderr)
            sys.exit(1)
        sys.exit(0)
    if args.allow_local_programs or args.server_url:
        parser.error('--server-url and --allow-local-programs require --mcp')
    if args.program_import or args.program_probe:
        from polar_sim.program_import import install, probe
        try:
            if args.program_import:
                from polar_sim.accounts import local_importer
                # Credentials are removed before the compatibility subprocess starts.
                password=os.environ.pop('POLARSIM_IMPORT_PASSWORD','')
                email=os.environ.pop('POLARSIM_IMPORT_EMAIL','')
                if not password and sys.stdin is not None and sys.stdin.isatty():
                    import getpass
                    email=input('Account email (blank for legacy admin): ')
                    password=getpass.getpass('Password: ')
                authorized=local_importer(args.data, email, password)
                del password
                result=install(args.program_import, authorize=authorized)
            else:
                result=probe(*args.program_probe)
            print(json.dumps(result,ensure_ascii=False),flush=True)
        except Exception as exc:
            print(json.dumps(dict(passed=False,error=str(exc)[:1000]),ensure_ascii=False),flush=True)
            sys.exit(1)
        sys.exit(0)
    if args.portable_start or args.portable_stop:
        from polar_sim.portable_runtime import run
        try:run(portable_root,'stop' if args.portable_stop else 'start',args.no_browser,args.stop_timeout)
        except Exception as exc:print('便携服务控制失败：'+str(exc),flush=True);sys.exit(1)
        sys.exit(0)
    if args.self_test:
        from concurrent.futures import ProcessPoolExecutor
        from polar_sim.silent_spawn import worker_context, console_status
        from polar_sim.model import normalize_code, normalize_config
        from polar_sim.decoder import run_chunk, worker_init, kernel_sha256
        code = normalize_code(dict(N=8, profile=[3,5,6,7], family='polar', name='self-test'))
        config = normalize_config(dict(snrs=[2.25], list_size=4, min_frames=1, max_frames=400,
                                      extended_max_frames=400, chunk_size=200, batch_size=7), [code])
        with ProcessPoolExecutor(max_workers=2, mp_context=worker_context(),
                                 initializer=worker_init, initargs=([],)) as pool:
            probes = [pool.submit(console_status, .2) for _ in range(2)]
            jobs = [pool.submit(run_chunk, 'self-test', code, config, 0, i, 200) for i in range(2)]
            results = [j.result(timeout=60) for j in jobs]
            consoles = [p.result(timeout=60) for p in probes]
            from polar_sim.scl_diagnostics import validate
            import numpy as np
            for result in results:
                validate(result['scl_records'],result,np.unpackbits(result['packed'],bitorder='little')[:result['frames']],8,4)
            if os.name == 'nt' and any(p['console_window'] for p in consoles):
                raise RuntimeError('Worker unexpectedly owns a console window')
        print(json.dumps(dict(ok=True, frames=sum(r['frames'] for r in results),
            errors=sum(r['errors'] for r in results), kernel_sha256=kernel_sha256(),
            version=__version__,bit_errors=sum(r['bit_errors'] for r in results),
            bit_total=sum(r['bit_total'] for r in results),
            scl_frames=sum(r['scl_frames'] for r in results),scl_errors=sum(r['scl_errors'] for r in results),
            scl_pruned=sum(r['scl_pruned'] for r in results),scl_competition=sum(r['scl_competition'] for r in results),
            worker_pids=sorted({r['worker_pid'] for r in results}),worker_consoles=consoles)))
        sys.exit(0)
    import uvicorn
    from polar_sim.web import create_app
    args.data.mkdir(parents=True, exist_ok=True)
    instance_lock = (args.data/'manager.lock').open('a+b')
    instance_lock.seek(0)
    if os.name == 'nt':
        import msvcrt
        if instance_lock.read(1) == b'':
            instance_lock.write(b'0')
            instance_lock.flush()
        instance_lock.seek(0)
        try:
            msvcrt.locking(instance_lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit('此数据目录已有管理器运行，拒绝重复启动。')
    else:
        import fcntl
        fcntl.flock(instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    app = create_app(args.data)
    if app.state.store.file_errors:raise SystemExit('数据文件校验失败：'+json.dumps(app.state.store.file_errors,ensure_ascii=False))
    if args.check_data:
        tasks=[t['id'] for t in app.state.store.tasks() if not t['chunks_deleted']]
        def progress(state):
            print('完整校验：任务 {}/{} · 当前 {} · chunks {} · 已检查归档 {} · {:.1f} 秒'.format(
                state['tasks_done'],state['tasks_total'],state['current_name'] or '已结束',state['chunks_done'],state['archives_checked'],state['elapsed_seconds']),flush=True)
        result=app.state.store.verification.batch(tasks,'full','command',progress)
        errors={k:r['error'] for k,r in result.items() if 'error' in r}
        print(json.dumps(dict(ok=not errors,data=str(args.data.resolve()),tasks=len(tasks),errors=errors)));sys.exit(1 if errors else 0)
    if args.check_structure:
        print(json.dumps(dict(ok=True,mode='structure',tasks=len(app.state.store.tasks()),message='配置与采样快照有效；已完成任务跳过 chunks，待续跑任务稍后后台增量核验')));sys.exit(0)
    print(f'Polar 仿真管理器：http://{args.host}:{args.port}/', flush=True)
    if app.state.auth.bootstrap:
        print(f'首次初始化码保存在：{args.data.resolve()/"first_login.json"}', flush=True)
    import secrets,psutil
    from polar_sim.io_utils import atomic_json
    # A reset during page reload on Windows can strand a Proactor socket in
    # Server.wait_closed(). HTTP is socket-only and capped at 64 connections.
    http_loop='asyncio:SelectorEventLoop' if sys.platform=='win32' else 'asyncio'
    server=uvicorn.Server(uvicorn.Config(app,host=args.host,port=args.port,workers=1,log_level='info',loop=http_loop,http='h11',ws='none',limit_concurrency=64))
    def shutdown():server.should_exit=True
    app.state.shutdown=shutdown;app.state.local_token=secrets.token_urlsafe(32)
    control=args.data/'local_control.json'
    atomic_json(control,dict(pid=os.getpid(),created=psutil.Process().create_time(),token=app.state.local_token,port=args.port,executable=str(Path(sys.executable).resolve()),install_directory=str(portable_root),data_directory=str(args.data.resolve())))
    try:server.run()
    finally:
        if control.exists() and json.loads(control.read_text(encoding='utf-8'))['token']==app.state.local_token:control.unlink()
