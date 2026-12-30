"""Durable local-file writes; JSON files are the authoritative data store."""
import hashlib
import json
import os
import time

def replace(source,target):
    for attempt in range(40):
        try:os.replace(source,target);return
        except PermissionError:
            if attempt==39:raise
            time.sleep(.025)

def atomic_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.tmp')
    with temporary.open('w',encoding='utf-8') as stream:
        stream.write(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
        stream.flush();os.fsync(stream.fileno())
    replace(temporary,path)

def file_sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for part in iter(lambda:stream.read(1024*1024),b''):h.update(part)
    return h.hexdigest()
