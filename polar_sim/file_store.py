"""Durable snapshots, segmented samples and an indexed hot path for live statistics."""
from copy import deepcopy
import csv
import hashlib
import io
import json
import math
import os
from .file_paths import StoragePath as Path
import re
import shutil
import threading
import time
import uuid

import numpy as np
from .programs import kernel_for, decoder_key, decoder_label
from .io_utils import atomic_json,file_sha,replace
from .model import digest,integer,normalize_code,normalize_config,point_summary
from .channels import normalize_channel,channel_key,channel_label,channel_csv,CHANNEL_CSV_FIELDS,sample_offset
from .temporal_stats import CI_FIELDS
from .segments import SegmentCatalog, segment_prefixes
from .access import LOCAL, check_owner, current_id, owner, safe_user, user_path, visible

class Store:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.root.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        from .progress_index import ProgressIndex
        self.progress_index = ProgressIndex(self.root)
        self._last_catalog = None
        self._segments={}
        self._chunk_layout_generation={}
        for folder in ('codes','sequences','plots','exports','events'):(self.root/folder).mkdir(exist_ok=True)
        self._settings={};self._libraries={};self._seqs={};self._rows={};self._paths={}
        self._cache={};self.file_errors=[];self._last_reload=0;self._last_stamp=0
        self._canonical_cache={};self._document_cache={};self._log_dedup={};self.log_error=None
        self.reload()
        from .verification import Verification
        self.verification=Verification(self)
        from datetime import datetime
        names=[p.stem for _,paths in self._libraries.values() for p in paths.values()]+list(self._seqs)+list(self._rows)
        names+=[folder for seq in self._seqs.values() for folder in seq['groups'].values()]
        names+=[row['batch_id'] for row in self._rows.values() if row.get('batch_id')]
        names+=[p.name for p in (self.root/'plots').glob('plot_*')]
        for name in names:
            try:self._last_stamp=max(self._last_stamp,int(datetime.strptime(name.split('_')[-1],'%Y%m%d%H%M%S%f').timestamp()*1000))
            except ValueError:continue

    def new_id(self,prefix):
        from datetime import datetime
        with self.lock:
            stamp=max(int(time.time()*1000),self._last_stamp+1)
            self._last_stamp=stamp
            value=datetime.fromtimestamp(stamp/1000).strftime('%Y%m%d%H%M%S')+f'{stamp%1000:03d}'
            return prefix+'_'+value


    def _safe(self,path,within=None):
        value=Path(path).resolve()
        if not value.is_relative_to(within or self.root):raise ValueError('文件路径越界')
        return value

    @staticmethod
    def _id(value):
        if not isinstance(value,str) or not re.fullmatch(r'(squence|task|plot|batch)_[0-9]{17}',value):raise ValueError('无效 ID')
        return value


    def _read(self,path):
        path=self._safe(path)
        stat=path.stat();stamp=(stat.st_mtime_ns,stat.st_size)
        previous=self._cache.get(path)
        if previous and previous[0]==stamp:return deepcopy(previous[1])
        value=json.loads(path.read_text(encoding='utf-8-sig'))
        self._cache[path]=(stamp,deepcopy(value))
        return value

    def _write(self,path,value):
        self._safe(path)
        atomic_json(path,value)
        self._cache.pop(path,None)

    def _library_dirs(self):
        yield LOCAL,self.root/'codes'
        for directory in (self.root/'users').glob('*/codes'):
            if re.fullmatch(r'[a-f0-9]{32}',directory.parent.name) and directory.resolve()==directory:
                yield directory.parent.name,directory

    @property
    def _codes(self):
        return self._libraries.get(current_id(),({},{}))[0]

    @property
    def _code_paths(self):
        return self._libraries.get(current_id(),({},{}))[1]

    def can_read_task(self,identity):
        row=self._rows.get(identity)
        return bool(row and row['sequence_id'] in self._seqs and visible(self._seqs[row['sequence_id']]))

    def _catalog_stamp(self):
        # Excludes the high-frequency chunks, CSV exports, cache and event journals.
        stamp=[]
        def scan(folder, names, prefix=None):
            found=[]
            with os.scandir(folder) as entries:
                for entry in entries:
                    if prefix and entry.name.startswith(prefix) and entry.is_dir(follow_symlinks=False):
                        found.append(folder/entry.name)
                    if names(entry.name):
                        stat=entry.stat()
                        stamp.append((entry.path,stat.st_mtime_ns,stat.st_size))
            return found
        scan(self.root,lambda n:n=='settings.json')
        for _,folder in self._library_dirs():scan(folder,lambda n:n.startswith('code_') and n.endswith('.json'))
        for directory in scan(self.root/'sequences',lambda n:False,'squence_'):
            for group in scan(directory,lambda n:n.endswith('.json') and n.startswith(('sequence','batch_')),'code_'):
                scan(group,lambda n:n in ('code.json','tasks.json'))
        return sorted(stamp)

    def reload(self,force=True):
        with self.lock:
            if not force and time.monotonic()-self._last_reload<1:return
            try:stamp=self._catalog_stamp()
            except OSError:stamp=None
            if not force and stamp is not None and self._last_catalog==stamp:
                self._last_reload=time.monotonic()
                return
            counters=self.progress_index.load()
            errors=[];libraries={};seqs={};rows={};task_paths={}
            batch_members={}
            def load(path,fn):
                try:return fn(self._read(path))
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    errors.append(dict(path=str(path.relative_to(self.root)),error=str(exc)))
            if (self.root/'settings.json').exists():
                settings=load(self.root/'settings.json',lambda v:v if isinstance(v,dict) else (_ for _ in ()).throw(ValueError('settings 应为对象')))
                if settings is not None:self._settings=settings
            for uid,path in ((uid,p) for uid,d in self._library_dirs() for p in sorted(d.glob('code_*.json'))):
                codes,paths=libraries.setdefault(uid,({},{}))
                def canonical(v):
                    stamp=self._cache[path][0];previous=self._canonical_cache.get(path)
                    if previous and previous[0]==stamp:return previous[1]
                    result=normalize_code(v);self._canonical_cache[path]=(stamp,result);return result
                c=load(path,canonical)
                if c is None:continue
                if c['code_hash'] in codes:
                    errors.append(dict(path=str(path.relative_to(self.root)),error=f"重复码：与 {paths[c['code_hash']].name} 相同，hash={c['code_hash']}"));continue
                codes[c['code_hash']]=c;paths[c['code_hash']]=path
            for path in sorted((self.root/'sequences').glob('squence_*/sequence.json')):
                def read_sequence(v):
                    identity=self._id(v['id'])
                    safe_user(owner(v))
                    if path.parent.name!=identity:raise ValueError('序列 ID 与目录名不一致')
                    if not isinstance(v['name'],str) or not 1<=len(v['name'].strip())<=160:raise ValueError('序列名称无效')
                    v['priority']=integer(v.get('priority',0),'序列优先级',0,100)
                    if v.get('stage') not in ('initial','extended'):raise ValueError('序列阶段无效')
                    if not isinstance(v.get('noise_domains'),list) or not isinstance(v.get('groups'),dict):raise ValueError('序列 groups/noise_domains 格式无效')
                    for folder in v['groups'].values():
                        if not re.fullmatch(r'code_[0-9]{17}',folder):raise ValueError('码组目录名无效')
                    return v
                value=load(path,read_sequence)
                if value is not None:seqs[value['id']]=value
            for sid,sequence in seqs.items():
                for code_hash,group in sequence['groups'].items():
                    folder=self._safe(self.sequence_dir(sid)/group)
                    path=folder/'tasks.json'
                    if not path.exists():continue
                    def snapshot_code(raw):
                        file=folder/'code.json'
                        stamp=self._cache[file][0]
                        saved=self._canonical_cache.get(file)
                        if saved and saved[0]==stamp:return saved[1]
                        code=normalize_code(raw)
                        self._canonical_cache[file]=(stamp,code)
                        return code
                    frozen_code=load(folder/'code.json',snapshot_code)
                    if frozen_code is None or frozen_code['code_hash']!=code_hash:
                        errors.append(dict(path=str((folder/'code.json').relative_to(self.root)),error='码快照身份与码组不一致'))
                        continue
                    def read_group(v):
                        if v.get('schema_version')!=1 or v.get('code_hash')!=code_hash or not isinstance(v.get('tasks'),list):raise ValueError('码组任务文件格式无效')
                        return v['tasks']
                    values=load(path,read_group)
                    if values is None:continue
                    for raw in values:
                        try:
                            v=deepcopy(raw);identity=self._id(v['id'])
                            if v['sequence_id']!=sid:raise ValueError('任务父序列不一致')
                            if v.get('batch_id'):
                                marker=self.sequence_dir(sid)/(self._id(v['batch_id'])+'.json')
                                if marker not in batch_members:
                                    batch_members[marker]=set(self._read(marker)['task_ids']) if marker.exists() else None
                                if batch_members[marker] is None:continue
                                if identity not in batch_members[marker]:raise ValueError('批次提交清单不包含该任务')
                            document=v['document'];self._validate_document(document)
                            if document['code_hash']!=code_hash:raise ValueError('采样码身份不一致')
                            document['codes']=[frozen_code]
                            if not v.get('chunks_deleted') and identity in counters:
                                sampling,updated,points=counters[identity]
                                if (sampling==document['sampling_hash'] and updated>v['updated']
                                        and len(points)==1 and points[0].get('next_chunk',-1)>=v['points'][0]['next_chunk']):
                                    v.update(points=points,updated=updated)
                            if len(document['codes'])!=1 or document['codes'][0]['code_hash']!=code_hash or len(document['config']['snrs'])!=1:raise ValueError('每个任务必须是当前码组的单码单 SNR 点')
                            if v['status'] not in ('queued','running','pausing','paused','initial_done','completed','failed'):raise ValueError('任务状态无效')
                            v['priority']=integer(v.get('priority',0),'任务优先级',0,100)
                            if len(v['points'])!=1:raise ValueError('任务必须有一个仿真点')
                            for point in v['points']:
                                if point['code_hash']!=code_hash or point['snr_index']!=0:raise ValueError('任务仿真点身份错误')
                                integer(point['frames'],'帧数');integer(point['errors'],'错误数',0,point['frames']);integer(point['next_chunk'],'批次索引')
                            normalized=normalize_config(dict(document['config'],**v['budget']),document['codes'],archived=True)
                            v['budget']={k:normalized[k] for k in ('min_frames','max_frames','extended_max_frames','auto_extend','adaptive')}
                            cap=v['budget']['extended_max_frames'] if v['stage']=='extended' else v['budget']['max_frames']
                            if cap<v['points'][0]['frames']:raise ValueError('预算上限低于已提交帧数')
                            if identity in rows:raise ValueError('重复任务 ID')
                            rows[identity]=v;task_paths[identity]=folder
                        except (ValueError,KeyError,TypeError) as exc:errors.append(dict(path=str(path.relative_to(self.root)),error=str(exc)))
            self._libraries=libraries;self._seqs=seqs;self._rows=rows;self._paths=task_paths
            self._last_catalog=stamp
            self.file_errors=errors;self._last_reload=time.monotonic()
            return dict(codes=len(self._codes),sequences=len(seqs),tasks=len(rows),errors=errors)


    @staticmethod
    def _validate_document(document):
        if not isinstance(document,dict) or not re.fullmatch('[0-9a-f]{64}',document.get('code_hash','')) or not isinstance(document.get('config'),dict):raise ValueError('采样快照格式无效')
        scientific={k:v for k,v in document.items() if k not in ('sampling_hash','codes')}
        if document.get('sampling_hash')!=digest(scientific):raise ValueError('采样快照已被修改，sampling_hash 不匹配；请创建新任务')

    def filesystem_status(self,refresh=True):
        if refresh:self.reload(False)
        return dict(storage='hybrid',progress_index=self.progress_index.status(),root=str(self.root),errors=deepcopy(self.file_errors),editable=['codes/code_*.json','sequences/squence_*/sequence.json','sequences/squence_*/code_*/tasks.json 元数据/预算','plots/plot_*/plot.json'])


    def setting(self,key,default=None):
        with self.lock:self.reload(False);return deepcopy(self._settings.get(key,default))

    def set_setting(self,key,value):
        with self.lock:
            self.reload(False);self._settings[key]=deepcopy(value);self._write(self.root/'settings.json',self._settings)

    def codes(self):
        with self.lock:self.reload(False);return deepcopy(sorted(self._codes.values(),key=lambda c:c['name']))

    def save_code(self,raw,original_id=None):
        code=normalize_code(raw)
        with self.lock:
            self.reload(True)
            if original_id is not None and original_id not in self._codes:raise KeyError('被编辑的原码不存在，请重新加载')
            duplicate=self._codes.get(code['code_hash'])
            if duplicate and original_id!=code['code_hash']:raise ValueError(f"完全相同的码已存在：{duplicate['name']}，code_hash={code['code_hash']}。修改名称或描述不能产生新码。")
            path=self._code_paths.get(original_id) or user_path(self.root)/'codes'/(self.new_id('code')+'.json')
            self._write(path,code);self.reload(True)
            return code


    def import_codes(self,raw,name=None):
        if isinstance(raw,str):raw=json.loads(raw.lstrip('\ufeff'))
        if isinstance(raw,dict) and isinstance(raw.get('codes'),list):raw=raw['codes']
        items=raw if isinstance(raw,list) else [raw]
        if not 1<=len(items)<=1000:raise ValueError('一次导入 1～1000 个码')
        values=[normalize_code(item,name if len(items)==1 else None) for item in items]
        with self.lock:
            self.reload(True)
            seen=set(self._codes)
            for c in values:
                if c['code_hash'] in seen:raise ValueError(f"重复码：{self._codes.get(c['code_hash'],c)['name']}（{c['code_hash']}），整批未导入")
                seen.add(c['code_hash'])
            for c in values:self._write(user_path(self.root)/'codes'/(self.new_id('code')+'.json'),c)
            self.reload(True)
            return values

    def sequence_dir(self,identity):return self._safe(self.root/'sequences'/self._id(identity))

    def task_dir(self,identity):
        self._id(identity)
        with self.lock:
            self.reload(False)
            if not self.can_read_task(identity):raise KeyError('任务不存在')
            return self._safe(self._paths[identity])

    def chunk_directories(self,identity,code_hash,snr_index):
        task=self.get_task(identity)
        if code_hash!=task['codes'][0]['code_hash'] or snr_index!=0:raise ValueError('未知码/SNR 点')
        return [self.task_dir(identity)/'chunks']


    def chunk_marker(self,identity,code_hash,snr_index,index):
        index=integer(index,'批次索引')
        return self.chunk_directories(identity,code_hash,snr_index)[0]/f'{identity}_{index:08d}.json'


    def chunk_markers(self,identity,code_hash,snr_index):
        self.chunk_directories(identity,code_hash,snr_index)
        task=self.get_task(identity)
        count=0 if task['chunks_deleted'] else task['points'][0]['next_chunk']
        return [self.chunk_record(identity,index) for index in range(count)]

    def chunk_catalog(self,identity):
        while True:
            with self.lock:
                known=self._segments.get(identity)
                if known is not None:return known
                generation=self._chunk_layout_generation.get(identity,0)
                folder=self.task_dir(identity)/'chunks'
            catalog=SegmentCatalog(folder,identity)
            with self.lock:
                if self._chunk_layout_generation.get(identity,0)==generation:
                    return self._segments.setdefault(identity,catalog)

    def chunk_record(self,identity,index):
        return self.chunk_catalog(identity).record(integer(index,'批次索引'))

    def segment_prefixes(self,identity,count):
        return segment_prefixes(self.task_dir(identity)/'chunks',identity,count)


    def create_sequence(self,name,description='',priority=0,note=''):
        from .naming import short_note
        note=short_note(note)
        if not isinstance(name,str) or not 1<=len(name.strip())<=160:raise ValueError('序列名称长度应为 1～160')
        if not isinstance(description,str) or len(description)>4000:raise ValueError('描述过长')
        identity=self.new_id('squence')
        value=dict(groups={},task_type='statistics',note=note,owner_id=current_id(),id=identity,name=name.strip(),description=description,priority=integer(priority,'序列优先级',0,100),created=time.time(),updated=time.time(),stage='initial',active_seconds=0,timing_base_frames=0,noise_domains=[])
        with self.lock:self._seqs[identity]=value;self._write(self.sequence_dir(identity)/'sequence.json',value)
        self.event(identity,'sequence_created','创建独立仿真序列')
        return self.get_sequence(identity)

    def update_sequence(self,identity,**changes):
        with self.lock:
            self.reload(False)
            if identity not in self._seqs:raise KeyError('序列不存在')
            check_owner(self._seqs[identity])
            if 'owner_id' in changes:raise ValueError('不能更改序列归属')
            value=deepcopy(self._seqs[identity]);value.update(changes,updated=time.time())
            if not isinstance(value['name'],str) or not 1<=len(value['name'].strip())<=160:raise ValueError('名称长度应为 1～160')
            if not isinstance(value['description'],str) or len(value['description'])>4000:raise ValueError('描述过长')
            value['priority']=integer(value['priority'],'序列优先级',0,100)
            self._write(self.sequence_dir(identity)/'sequence.json',value);self._seqs[identity]=value
            return self.get_sequence(identity)

    def add_active_seconds(self,identity,seconds):
        with self.lock:
            if identity in self._seqs:self.update_sequence(identity,active_seconds=self._seqs[identity]['active_seconds']+seconds)

    def get_sequence(self,identity,include_tasks=True):
        with self.lock:
            self.reload(False)
            if identity not in self._seqs:raise KeyError('序列不存在')
            check_owner(self._seqs[identity])
            value=deepcopy(self._seqs[identity])
            value.setdefault('task_type','statistics')
            tasks=[self.get_task(i) for i,r in sorted(self._rows.items(),key=lambda x:(-x[1]['priority'],x[1]['created'],x[0])) if r['sequence_id']==identity]
            states={t['status'] for t in tasks}
            value['status']=('empty' if not tasks else next((s for s in ('pausing','running','queued','failed','paused','initial_done') if s in states),'completed'))
            value.update(tasks_count=len(tasks),total_frames=sum(t['total_frames'] for t in tasks),converged_tasks=sum(all(p['precision_met'] for p in t['points']) for t in tasks),completed_tasks=sum(t['status']=='completed' for t in tasks))
            if include_tasks:value['tasks']=tasks
            return value

    def sequences(self,include_tasks=False):
        with self.lock:self.reload(False);return [self.get_sequence(i,include_tasks) for i,v in sorted(self._seqs.items(),key=lambda x:(-x[1]['priority'],x[1]['created'])) if visible(v)]

    def _create_row(self,sequence_id,name,codes,normalized,priority,scheduled,start,stage,batch_id=None):
        identity=self.new_id('task')
        budget={k:normalized[k] for k in ('min_frames','max_frames','extended_max_frames','auto_extend','adaptive')}
        immutable={k:v for k,v in normalized.items() if k not in budget}
        document=dict(schema_version=1,config=immutable,code_hash=codes[0]['code_hash'],kernel_sha256=kernel_for(immutable,codes),created=time.time())
        document['sampling_hash']=digest(document)
        document['codes']=deepcopy(codes)
        code_hash=codes[0]['code_hash'];sequence=self._seqs[sequence_id]
        if code_hash not in sequence['groups']:
            sequence=deepcopy(sequence);sequence['groups'][code_hash]=self.new_id('code')
            self._seqs[sequence_id]=sequence;self._write(self.sequence_dir(sequence_id)/'sequence.json',sequence)
        folder=self.sequence_dir(sequence_id)/sequence['groups'][code_hash]
        if not (folder/'code.json').exists():self._write(folder/'code.json',codes[0])
        row=dict(id=identity,name=name,sequence_id=sequence_id,status='queued' if start else 'paused',stage=stage,
            priority=priority,scheduled=scheduled,created=time.time(),updated=time.time(),error=None,chunks_deleted=0,
            points=[dict(code_hash=code_hash,snr_index=0,frames=0,errors=0,next_chunk=0,seconds=0)],
            batch_id=batch_id,document=document,budget=budget,budget_revision=0)
        self._paths[identity]=folder
        if not batch_id:self._persist_row(identity,row)
        self._rows[identity]=row
        return identity

    def _persist_new_groups(self,identities):
        groups={}
        for identity in identities:
            row=self._rows[identity]
            path=self._paths[identity]/'tasks.json'
            if path not in groups:
                groups[path]=self._read(path) if path.exists() else dict(schema_version=1,code_hash=row['document']['code_hash'],tasks=[])
            groups[path]['tasks'].append(self.serialize_row(row))
        for path,group in groups.items():
            if len({r['id'] for r in group['tasks']})!=len(group['tasks']):raise ValueError('任务 ID 冲突')
            self._write(path,group)

    def _persist_row(self,identity,row):
        folder=self._paths[identity];path=folder/'tasks.json'
        value=self._read(path) if path.exists() else dict(schema_version=1,code_hash=row['document']['code_hash'],tasks=[])
        matches=[i for i,v in enumerate(value['tasks']) if v['id']==identity]
        if len(matches)>1:raise ValueError('重复任务 ID，拒绝覆盖任务文件')
        if row is None:
            value['tasks']=[v for v in value['tasks'] if v['id']!=identity]
        elif matches:value['tasks'][matches[0]]=self.serialize_row(row)
        else:value['tasks'].append(self.serialize_row(row))
        self._write(path,value)
        self.progress_index.discard([identity])

    @staticmethod
    def serialize_row(row):
        return dict(row,document={k:v for k,v in row['document'].items() if k!='codes'})


    def create_batch(self,sequence_id,code_ids,list_sizes,config,priority=0,scheduled=0,start=True,overrides=None,preview=False,channels=None,baseline_task_id=None,note=''):
        if not isinstance(config,dict):raise ValueError('config 应为对象')
        priority=integer(priority,'任务优先级',0,100)
        if type(start) is not bool:raise ValueError('start 应为布尔值')
        try:scheduled=float(scheduled)
        except (ValueError,TypeError):raise ValueError('预约时间无效') from None
        if not 0<=scheduled<10**12:raise ValueError('预约时间无效')
        if not isinstance(list_sizes,list) or not list_sizes:raise ValueError('列表大小不能为空')
        list_sizes=[integer(L,'L',1,1024) for L in list_sizes]
        if len(set(list_sizes))!=len(list_sizes):raise ValueError('列表大小重复')
        direct=None
        if 'source_bits' in config:
            if code_ids not in (None,[]):
                raise ValueError('无编码模式请留空 code_ids，不能同时指定码和 source_bits')
            from .signal_chain_v1 import uncoded
            direct=uncoded(config['source_bits'])
            code_ids=[direct['code_hash']]
            config=dict({'decoder':'hard_bits'},**config)
        if not isinstance(code_ids,list) or not code_ids or any(not isinstance(i,str) for i in code_ids) or len(set(code_ids))!=len(code_ids):raise ValueError('请选择互不重复的码')
        with self.lock:
            sequence=(dict(id=None,name='',noise_domains=[],tasks_count=0,tasks=[]) if sequence_id is None and preview
                      else self.get_sequence(sequence_id))
            if sequence.get('comparison'):raise ValueError('对比任务已固定方案，不能追加单个任务')
            baseline = self.get_task(baseline_task_id) if baseline_task_id else None
            if direct is None and any(i not in self._codes for i in code_ids):raise ValueError('有未导入的码')
            codes=[direct] if direct else [self._codes[i] for i in code_ids]
            if channels is not None:
                if 'channel' in config:raise ValueError('channels 与 config.channel 只能二选一')
                if not isinstance(channels,list) or not 1<=len(channels)<=32:raise ValueError('一次选择 1～32 个信道配置')
                if any(not isinstance(c,dict) for c in channels):raise ValueError('channels 每项应为对象')
            else:channels=[config.get('channel')]
            from .program_routes import check_signal_refs
            check_signal_refs(self,codes,config,channels)
            if 'waveform' in config:
                from .signal_chain_v1 import combine
                config=dict(config)
                wave=config.pop('waveform')
                channel_sets={c['N']:[combine(ch,wave,c['N']) for ch in channels] for c in codes}
            else:
                channel_sets={c['N']:[normalize_channel(ch,c['N']) for ch in channels] for c in codes}
            for values in channel_sets.values():
                if len({channel_key(ch) for ch in values})!=len(values):raise ValueError('存在重复或等价的信道配置')
            valid=[normalize_config(dict(config,list_size=L,channel=ch),[c]) for c in codes for L in list_sizes for ch in channel_sets[c['N']]]
            from .program_routes import check_admission
            check_admission(self,valid)
            snrs=valid[0]['snrs']
            if len(code_ids)*len(list_sizes)*len(snrs)*len(channels)+sequence['tasks_count']>2000:raise ValueError('每个序列最多 2000 个任务')
            domains=list(sequence['noise_domains'])
            for snr in snrs:
                if snr not in domains:domains.append(snr)
            existing={(t['codes'][0]['code_hash'],t['points'][0]['EbN0_dB'],t['config']['list_size'],channel_key(t['config'].get('channel')),decoder_key(t['config'])) for t in sequence['tasks']}
            if any((c['code_hash'],s,L,channel_key(ch),decoder_key(valid[0])) in existing for c in codes for s in snrs for L in list_sizes for ch in channel_sets[c['N']]):raise ValueError('序列中已有相同码/SNR/L/信道配置任务（含译码器及其参数）')
            overrides=overrides or {}
            if not isinstance(overrides,dict):raise ValueError('overrides 应为对象')
            from .naming import rules, short_note, task_name
            note=short_note(note)
            pattern=rules(self).get('task')
            planned=[]
            for c in codes:
                for L in list_sizes:
                    for ch in channel_sets[c['N']]:
                        for snr in snrs:
                            index=str(len(planned));change=overrides.get(index,{})
                            if not isinstance(change,dict) or set(change)-{'adaptive','max_frames'}:raise ValueError('单任务只能覆盖 adaptive / max_frames')
                            point_config={k:v for k,v in config.items() if k not in ('snr_start','snr_stop','snr_step')}
                            cfg=normalize_config(dict(point_config,**change,list_size=L,snrs=[snr],rng_snr_index=domains.index(snr),channel=ch),[c])
                            if (cfg.get('channel') or {}).get('episode_frames', 1) > 1:
                                cfg['episode_stopping'] = 'complete_episode_v1'
                            if baseline:
                                from .pairing import inherit_stream
                                cfg = inherit_stream(cfg, baseline)
                            name=f"{c['name']} · {snr:g} dB · L={L}"+(' · '+channel_label(ch) if ch else '')
                            if cfg['decoder']!='scl_fast':
                                name+=f" · {decoder_label(cfg)} · {decoder_key(cfg)[:8]}"
                            name=task_name(pattern,name,sequence,c,cfg,len(planned)+sequence['tasks_count'])
                            planned.append(dict(index=index,code=c,config=cfg,name=name,note=note))
            if set(overrides)-{p['index'] for p in planned}:raise ValueError('单任务设置索引越界')
            if preview:return dict(sequence_id=sequence_id,sequence_name=sequence['name'],priority=priority,scheduled=scheduled,start=start,tasks=planned)
            return self.publish_plan(sequence,planned,domains,priority,scheduled,start)

    def publish_plan(self,sequence,planned,domains,priority,scheduled,start):
        with self.lock:
            sequence_id=sequence['id']
            created=[];folders=[];batch_id=self.new_id('batch')
            # Durable marker publishes all jobs together. Before it exists, restart ignores them.
            try:
                for item in planned:
                    created.append(self._create_row(sequence_id,item['name'],[item['code']],item['config'],priority,scheduled,start,sequence['stage'],batch_id))
                    self._rows[created[-1]].update({k:item[k] for k in ('note','task_type','variant','point_index') if k in item})
                    folders.append(self._paths[created[-1]])
                self._persist_new_groups(created)
                self.update_sequence(sequence_id,noise_domains=domains)
                self._write(self.sequence_dir(sequence_id)/(batch_id+'.json'),dict(task_ids=created,created=time.time()))
            except Exception:
                for identity,path in zip(created,folders):
                    # A timed reload may have hidden this unpublished batch already.
                    self._paths[identity]=path
                    if (path/'tasks.json').exists():self._persist_row(identity,None)
                    self._rows.pop(identity,None);self._paths.pop(identity,None)
                raise
            self.reload(True)
            self.event(sequence_id,'batch_created',f'创建 {len(created)} 个单点任务')
            tasks=[self.get_task(i) for i in created]
            self.remember_seeds(tasks)
            return tasks



    def get_task(self,identity,include_points=True):
        with self.lock:
            self.reload(False)
            if not self.can_read_task(identity):raise KeyError('任务不存在')
            value=deepcopy(self._rows[identity]);document=value['document'];value['config']=dict(document['config'],**value['budget'])
            value.update(decoder_id=decoder_key(value['config']),decoder_label=decoder_label(value['config']),channel_id=channel_key(value['config'].get('channel')),channel_label=channel_label(value['config'].get('channel')))
            value.setdefault('task_type','statistics')
            value['sequence_note']=self._seqs[value['sequence_id']].get('note','')
            value['relative_folder']=str(self._paths[identity].relative_to(self.root)).replace('\\','/')
            ids={p['code_hash'] for p in value['points']};value['codes']=[c for c in document['codes'] if c['code_hash'] in ids]
            value['cap']=value['config']['extended_max_frames'] if value['stage']=='extended' else value['config']['max_frames']
            if include_points:
                cmap={c['code_hash']:c for c in value['codes']}
                for p in value['points']:
                    c=cmap[p['code_hash']];p['task_id']=identity
                    p.update(point_summary(p['errors'],p['frames'],value['config'],value['cap'],p.get('temporal')))
                    p.update(BER=p['bit_errors']/p['bit_total'] if p.get('bit_total') else None,
                             ber_complete=bool(p.get('ber_frames')==p['frames'] and p['frames']>0))
                    p['scl_complete']=bool(p.get('scl_frames')==p['frames'] and p['frames']>0)
                    p.update(name=c['name'],profile_hash=c['profile_hash'],support_hash=c['support_hash'],EbN0_dB=value['config']['snrs'][p['snr_index']])
                value.update(total_frames=sum(p['frames'] for p in value['points']),total_errors=sum(p['errors'] for p in value['points']),converged_points=sum(p['precision_met'] for p in value['points']))
            else:value.pop('points',None)
            return value

    def tasks(self):
        with self.lock:self.reload(False);return [self.get_task(i) for i,r in sorted(self._rows.items(),key=lambda x:(-x[1]['priority'],x[1]['created'])) if self.can_read_task(i)]

    def update_task(self,identity,**changes):
        with self.lock:
            self.get_task(identity)
            row=deepcopy(self._rows[identity]);row.update(changes,updated=time.time())
            self._persist_row(identity,row);self._rows[identity]=row
            return self.get_task(identity)


    def status(self,identity,status,error=None,stage=None):
        return self.update_task(identity,status=status,error=error,**({'stage':stage} if stage else {}))

    def event(self,identity,kind,message,*,level=None,category=None,sequence_id=None,details=None,context=None):
        with self.lock:
            row=self._rows.get(identity)
            sid=sequence_id or (identity if identity in self._seqs else row['sequence_id'] if row else None)
            seq=self._seqs.get(sid,{})
            if context:
                sid=context['sequence_id'];seq=dict(name=context['sequence_name'],owner_id=context.get('owner_id',current_id()))
                row=context.get('row',row)
            level=level or ('error' if kind in ('failed','scheduler_error') else 'warning' if kind in ('frame_cap','initial_done') else 'info')
            category=category or ('progress' if kind=='progress' else 'configuration' if kind in ('resources','budget_updated','sequence_edited') else 'storage' if kind in ('audit','deleted') else 'lifecycle' if kind.startswith('sequence_') or kind=='scheduler_error' else 'task')
            value=dict(id=str(time.time_ns()),at=time.time(),sequence_id=sid,sequence_name=seq.get('name'),
                task_id=identity if row else None,task_name=row.get('name') if row else None,
                level=level,category=category,kind=kind,message=str(message)[:4000])
            if details is not None:value['details']=details
            if row:
                cfg=row['document']['config']
                value['sampling']=dict(seed=cfg['seed'],list_size=cfg['list_size'],snrs=cfg['snrs'],code_hash=row['document']['code_hash'])
            if level=='error':
                signature=(identity,kind,str(message));previous=self._log_dedup.get(signature,0)
                if time.monotonic()-previous<30:return
                self._log_dedup={k:v for k,v in self._log_dedup.items() if time.monotonic()-v<30}
                self._log_dedup[signature]=time.monotonic()
            payload=(json.dumps(value,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')
            targets=[user_path(self.root,owner(seq) if sid else current_id())/'events'/'events.jsonl']
            if sid in self._seqs:targets.append(self.sequence_dir(sid)/'events.jsonl')
            for path in targets:
                try:
                    self._safe(path).parent.mkdir(exist_ok=True,parents=True)
                    with self._safe(path).open('a+b') as stream:
                        stream.seek(0,2)
                        if stream.tell():
                            stream.seek(-1,2)
                            if stream.read(1)!=b'\n':stream.write(b'\n')
                        stream.write(payload)
                except OSError as exc:self.log_error=str(exc)


    def events(self,sequence_id=None,*,cursor=None,limit=25,level='',category='',query='',task_id=''):
        from .journal import read_page
        with self.lock:
            if sequence_id:
                self._id(sequence_id);self.reload(False)
                if sequence_id not in self._seqs:raise KeyError('序列不存在')
                check_owner(self._seqs[sequence_id])
            path=self._safe(self.sequence_dir(sequence_id)/'events.jsonl' if sequence_id else user_path(self.root)/'events'/'events.jsonl')
        return read_page(path,cursor=cursor,limit=limit,level=level,category=category,query=query,task_id=task_id)

    def remember_seeds(self,tasks):
        with self.lock:
            path=user_path(self.root)/'seeds.json'
            registry=self._read(path) if path.exists() else dict(schema_version=1,seeds={})
            for task in tasks:
                seed=task['config']['seed'];now=task['created'];seq=self._seqs[task['sequence_id']]
                record=registry['seeds'].setdefault(seed,dict(seed=seed,first_used=now,uses=0))
                record.update(last_used=now,uses=record['uses']+1,sequence_id=seq['id'],sequence_name=seq['name'])
            self._write(path,registry)

    def seeds(self,query='',offset=0,limit=25,starred=False,order='recent'):
        from .seed_library import search
        return search(self,query,offset,limit,starred,order)

    def save_plot(self,value,identity=None):
        identity=self._id(identity) if identity else self.new_id('plot')
        if not isinstance(value,dict) or not isinstance(value.get('name'),str) or not 1<=len(value['name'].strip())<=160:raise ValueError('绘图名称长度应为 1～160')
        value=dict(value,id=identity,updated=time.time())
        with self.lock:self._write(user_path(self.root)/'plots'/identity/'plot.json',value)
        return value

    def plots(self):
        with self.lock:return [self._read(p) for p in sorted((user_path(self.root)/'plots').glob('*/plot.json'))]

    def commit(self,task,result):
        identity=result['task_id']
        if '_observations' in result or task['config'].get('outputs') or 'measurements' in result:
            from . import measurements
            measurements.finalize(result)
            measurements.validate(result,task['config'])
        # Compress and hash exactly once, outside the catalog lock.
        extra={}
        if 'packed_bit_errors' in result:
            counts=np.asarray(result['packed_bit_errors'],dtype=np.uint32)
            if counts.shape!=(result['frames'],) or int(counts.sum())!=result['bit_errors'] or np.any(counts>task['codes'][0]['N' if task['config']['decoder']=='hard_bits' else 'payload']):raise ValueError('BER 位错误计数与批次统计不一致')
            extra['bit_errors']=counts
        if 'scl_records' in result:extra['scl_errors']=result['scl_records']
        stream=io.BytesIO()
        np.savez_compressed(stream,packed_errors=result['packed'],frames=result['frames'],**extra)
        archive=stream.getvalue()
        archive_hash=hashlib.sha256(archive).hexdigest()
        self.chunk_catalog(identity)
        with self.lock:
            catalog=self.chunk_catalog(identity)
            current=self._rows[identity]
            if current['chunks_deleted']:raise ValueError('已归档，不能继续提交')
            if current['document']['sampling_hash']!=task['document']['sampling_hash']:raise ValueError('采样快照已改变，拒绝混合样本')
            row=dict(current,points=deepcopy(current['points']))
            point=next((p for p in row['points'] if (p['code_hash'],p['snr_index'])==(result['code_hash'],result['snr_index'])),None)
            if point is None or point['next_chunk']!=result['chunk']:raise ValueError('批次提交不是连续前缀')
            flags=np.unpackbits(result['packed'],bitorder='little')[:result['frames']]
            if len(flags)!=result['frames'] or int(flags.sum())!=result['errors']:raise ValueError('错误位图与批次计数不一致')
            channel = task['config'].get('channel') or {}
            if channel.get('sampler') in ('flat_coherent_iq_v2','plugin_v1','iq_chain_v1','reference_llr_v1') and result.get('start_frame') != point['frames']:
                raise ValueError('时变/QPSK 批次的绝对帧位置不连续')
            from .temporal_stats import consume, episode_size
            size = episode_size(task['config'])
            if size > 1:
                result['temporal_after'] = consume(point.get('temporal'), flags, point['frames'], size)
            from .scl_diagnostics import validate,accumulate
            if ('scl_frames' in result)!=('scl_records' in result):raise ValueError('SCL 记录与覆盖帧数需同时提供')
            if 'scl_frames' in result:
                if 'scl_records' not in result:raise ValueError('SCL 批次缺少错误记录')
                validate(result['scl_records'],result,flags,task['codes'][0]['N'],task['config']['list_size'])
            index=result['chunk']
            if catalog.first is None and (catalog.folder/f'{identity}_{index:08d}.json').exists():raise ValueError('拒绝覆盖已提交样本')
            metadata={k:v for k,v in result.items() if k not in ('packed','packed_bit_errors','scl_records')}
            metadata.update(sampling_hash=task['document']['sampling_hash'],kernel_sha256=task['document']['kernel_sha256'],archive_sha256=archive_hash,stage=task['stage'])
            # After any I/O error, re-read the on-disk frontier before a retry.
            try:record=catalog.append(index,metadata,archive)
            except BaseException:
                self._segments.pop(identity,None)
                raise
            point.update(frames=point['frames']+result['frames'],errors=point['errors']+result['errors'],next_chunk=point['next_chunk']+1,seconds=point['seconds']+result['seconds'])
            if 'temporal_after' in result:point['temporal'] = result['temporal_after']
            if 'bit_errors' in result:
                for field in ('bit_errors','ber_frames','bit_total'):point[field]=point.get(field,0)+result[field]
            accumulate(point,result)
            if 'measurements' in result:
                from .measurements import merge
                merge(point,result)
            row['updated']=max(time.time(),math.nextafter(row['updated'],math.inf))
            if not self.progress_index.update(row):
                self._persist_row(identity,row)
            self._rows[identity]=row
            self.verification.note_commit(task,metadata,record,point)

    def audit_task(self,identity,mode='full'):
        return self.verification.audit(identity,mode)

    def recover(self,audit=True):
        for task in self.tasks():
            if task['status'] in ('queued','running','pausing'):
                try:
                    if audit:self.audit_task(task['id'])
                    self.status(task['id'],'paused' if task['status']=='pausing' else 'queued')
                    if audit:self.publish(task['id'])
                except Exception as exc:self.status(task['id'],'failed',str(exc));self.event(task['id'],'failed',str(exc))

    @staticmethod
    def csv_bytes(tasks,sequence_id=None):
        from .scl_diagnostics import COUNTERS
        stream=io.StringIO(newline='');writer=csv.writer(stream)
        writer.writerow(['sequence_id','task_id','label','N','payload','code_hash','profile_hash','support_hash','EbN0_dB','EsN0_dB','L','decoder','seed','frames','errors','FER','CS_lower','CS_upper','status','EsN0_BPSK_dB','EsN0_QPSK_dB','BER','bit_errors','bit_total','ber_frames','ber_complete',*COUNTERS,'scl_complete',*CHANNEL_CSV_FIELDS,*CI_FIELDS,'rng_snr_index','stop_rule','fer_target','stop_reason','episode_stopping','chunk_size','frame_start','frame_end_exclusive','decoder_id','decoder_version','decoder_parameters','programs_json','sequence_note','task_note','code_note','bit_reference','sample_snr_db'])
        ordered=sorted(tasks,key=lambda t:(t['codes'][0]['name'],t['codes'][0]['code_hash'],t['config']['list_size'],channel_key(t['config'].get('channel')),t['config']['snrs'][0]))
        for task in ordered:
            codes={c['code_hash']:c for c in task['codes']}
            for p in sorted(task['points'],key=lambda p:(p['code_hash'],p['EbN0_dB'])):
                c=codes[p['code_hash']]
                offset=sample_offset(task['config'].get('channel'),c['N'],c['payload'])
                esn0=p['EbN0_dB']+10*math.log10(c['payload']/c['N'])
                writer.writerow([sequence_id or task['sequence_id'],task['id'],p['name'],c['N'],c['payload'],p['code_hash'],p['profile_hash'],p['support_hash'],p['EbN0_dB'],esn0,task['config']['list_size'],task['config']['decoder'],task['config']['seed'],p['frames'],p['errors'],p['FER'],*p['confidence_sequence'],p['status'],esn0,esn0+10*math.log10(2),p.get('BER') if p.get('BER') is not None else '',p.get('bit_errors',''),p.get('bit_total',''),p.get('ber_frames',''),p.get('ber_complete',''),*[p.get(k,'') for k in COUNTERS],p.get('scl_complete','') if 'scl_frames' in p else '',*channel_csv(task['config'].get('channel')).values(),*[p.get(k,'') for k in CI_FIELDS],
                    task['config'].get('rng_snr_index',0),task['config'].get('stop_rule','relative'),task['config'].get('fer_target',''),
                    p.get('stop_reason',p['status']),task['config'].get('episode_stopping','chunk'),task['config']['chunk_size'],0,p['frames'],decoder_key(task['config']),
                    task['config'].get('programs',{}).get('decoder',{}).get('version',''),
                    json.dumps(task['config'].get('decoder_parameters',{}),ensure_ascii=False,sort_keys=True),
                    json.dumps(task['config'].get('programs',{}),sort_keys=True),
                    task.get('sequence_note',''),task.get('note',''),c.get('metadata',{}).get('note',''),
                    task['config'].get('bit_reference','payload'),p['EbN0_dB']+offset if offset is not None else ''])
        return stream.getvalue().encode('utf-8-sig')

    def scl_error_csv(self,task,markers):
        """Read a pinned immutable snapshot one chunk at a time, never all errors."""
        from .scl_diagnostics import RECORD_DTYPE,FLAG_FIELDS,validate
        stream=io.StringIO(newline='');writer=csv.writer(stream)
        fields=list(RECORD_DTYPE.names)
        writer.writerow(['task_id','code_hash','snr_index','EbN0_dB','L','seed','chunk','frame_in_point',
                         *fields,'cause_name',*[k for _,k in FLAG_FIELDS],'scl_kernel_sha256',*CHANNEL_CSV_FIELDS])
        yield stream.getvalue().encode('utf-8-sig');stream.seek(0);stream.truncate(0)
        offsets={}
        for record in markers:
            meta=record.metadata();key=(meta['code_hash'],meta['snr_index']);offset=offsets.get(key,0)
            offsets[key]=offset+meta['frames']
            if 'scl_frames' not in meta:continue
            with np.load(io.BytesIO(record.archive_bytes(meta)),allow_pickle=False) as packed:
                items=packed['scl_errors'];fer=np.unpackbits(packed['packed_errors'],bitorder='little')[:meta['frames']]
                validate(items,meta,fer,task['codes'][0]['N'],task['config']['list_size'])
                for index,item in enumerate(items):
                    values=[item[k].item() for k in fields]
                    values=['' if isinstance(v,float) and not math.isfinite(v) else v for v in values]
                    writer.writerow([task['id'],meta['code_hash'],meta['snr_index'],task['config']['snrs'][meta['snr_index']],
                        task['config']['list_size'],task['config']['seed'],meta['chunk'],offset+int(item['frame']),*values,
                        'pruned' if item['cause']==1 else 'terminal_competition',
                        *[int(bool(item['flags']&flag)) for flag,_ in FLAG_FIELDS],meta.get('scl_kernel_sha256',''),*channel_csv(task['config'].get('channel')).values()])
                    if index%1000==999:
                        yield stream.getvalue().encode('utf-8');stream.seek(0);stream.truncate(0)
            if stream.tell():yield stream.getvalue().encode('utf-8');stream.seek(0);stream.truncate(0)

    def selected_tasks(self,identity,task_ids):
        if not isinstance(task_ids,list) or not task_ids or len(task_ids)>2000 or len(set(task_ids))!=len(task_ids):raise ValueError('请选择 1～2000 个不同任务')
        tasks={t['id']:t for t in self.get_sequence(identity)['tasks']}
        if any(i not in tasks for i in task_ids):raise ValueError('所选任务必须全部属于当前序列')
        return [tasks[i] for i in task_ids]

    def publish(self,identity):
        with self.lock:
            folder=self.task_dir(identity)
            jobs=[self.get_task(i) for i,p in self._paths.items() if p==folder]
            from . import __version__
            result=folder/('fer-v'+__version__+'.csv')
            temporary=result.with_name(result.name+'.tmp');temporary.write_bytes(self.csv_bytes(jobs));replace(temporary,result)


    def publish_sequence(self,identity):
        with self.lock:
            sequence=self.get_sequence(identity);folder=self.sequence_dir(identity)
            self._write(folder/'summary.json',sequence)
            from . import __version__
            result=folder/('fer-v'+__version__+'.csv')
            temporary=result.with_name(result.name+'.tmp');temporary.write_bytes(self.csv_bytes(sequence['tasks'],identity));replace(temporary,result)
            return folder

    def delete(self,kind,identity):
        if kind=='chunks':
            from .frame_archive import archive_task
            return archive_task(self,identity,'statistics')
        with self.lock:
            if kind=='code':
                self.reload(True)
                if identity not in self._code_paths:raise KeyError('码不存在')
                self._safe(self._code_paths[identity],user_path(self.root)/'codes').unlink();self.reload(True);return
            context=None
            if kind=='sequence':
                sequence=self.get_sequence(identity)
                context=dict(sequence_id=identity,sequence_name=sequence['name'])
                if any(t['status'] not in ('paused','completed','failed','initial_done') for t in sequence['tasks']):raise ValueError('请先暂停序列中的全部任务')
                target=self._safe(self.sequence_dir(identity),self.root/'sequences')
                if target.exists():shutil.rmtree(target)
                self.progress_index.discard([t['id'] for t in sequence['tasks']])
            else:
                task=self.get_task(identity)
                context=dict(sequence_id=task['sequence_id'],sequence_name=self._seqs[task['sequence_id']]['name'],row=self._rows[identity])
                if task['status'] not in ('paused','completed','failed','initial_done'):raise ValueError('请先暂停任务并等待当前批次结束后再删除')
                folder=self.task_dir(identity)
                if kind=='task':
                    if self._seqs[task['sequence_id']].get('comparison'):raise ValueError('请整体删除对比序列，不能删除单个方案')
                    for file in (folder/'chunks').glob(identity+'_*'):
                        self._safe(file,self.root/'sequences').unlink()
                    from .compaction import remove_owned_directories
                    remove_owned_directories(folder/'chunks',identity)
                    self._segments.pop(identity,None)
                    self._persist_row(identity,None);self._rows.pop(identity,None);self._paths.pop(identity,None)
                elif kind=='results':
                    for file in folder.glob('fer*.csv'):self._safe(file,self.root/'sequences').unlink()
                else:raise ValueError('未知删除类型')
            self.reload(True);self.event(identity,'deleted',f'经二次确认删除：{kind}',context=context)

