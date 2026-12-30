"""A spawn context whose Windows workers never allocate a console window.

CPython's Windows spawn Popen does not expose process creation flags. Reuse its
initializer with an isolated WinAPI namespace, so pipe/handle cleanup, venv and
frozen-executable handling remain CPython's own implementation. No global
WinAPI or multiprocessing context is patched, including concurrent launches.
"""
import multiprocessing
import os

if os.name == 'nt':
    import subprocess
    from types import FunctionType
    from multiprocessing.context import SpawnContext, SpawnProcess
    from multiprocessing.popen_spawn_win32 import Popen

    class _WindowlessAPI:
        def __init__(self, api):
            self.api = api

        def __getattr__(self, name):
            return getattr(self.api, name)

        def CreateProcess(self, application, command, process_attrs, thread_attrs,
                          inherit_handles, flags, environment, directory, startup):
            return self.api.CreateProcess(application, command, process_attrs,
                thread_attrs, inherit_handles, flags | subprocess.CREATE_NO_WINDOW,
                environment, directory, startup)

    _namespace = dict(Popen.__init__.__globals__)
    _namespace['_winapi'] = _WindowlessAPI(_namespace['_winapi'])

    class _SilentPopen(Popen):
        __init__ = FunctionType(Popen.__init__.__code__, _namespace,
                                '__init__', Popen.__init__.__defaults__)

    class SilentSpawnProcess(SpawnProcess):
        @staticmethod
        def _Popen(process_obj):
            return _SilentPopen(process_obj)

    class SilentSpawnContext(SpawnContext):
        Process = SilentSpawnProcess

def worker_context():
    return SilentSpawnContext() if os.name == 'nt' else multiprocessing.get_context('spawn')

def console_status(delay=0):
    """Small worker-side diagnostic used by installation self-tests."""
    if delay:
        import time
        time.sleep(delay)
    if os.name == 'nt':
        import ctypes
        ctypes.windll.kernel32.GetConsoleWindow.restype = ctypes.c_void_p
        handle = ctypes.windll.kernel32.GetConsoleWindow() or 0
    else:
        handle = 0
    return dict(pid=os.getpid(),console_window=handle)
