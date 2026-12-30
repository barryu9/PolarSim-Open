"""Incremental recovery and optional full verification of immutable chunks.

The disposable cache is not evidence of byte integrity: fast mode compares file
sizes/timestamps and checks changed files plus the final two archives. Full mode
always hashes and decompresses every archive. All slow I/O runs outside Store.lock.
"""
from copy import deepcopy
import io,json,math,os,threading,time
import numpy as np
from .file_paths import StoragePath as Path
from .io_utils import atomic_json,file_sha
from .model import digest,integer
from .programs import kernel_for, check_config
from .scl_diagnostics import COUNTERS,accumulate,validate
from .temporal_stats import episode_size,consume,validate_state
from .segments import SegmentCatalog, _NAME, packed_files, packed_receipt

CACHE_VERSION=1
TOTALS=('frames','errors','seconds','bit_errors','ber_frames','bit_total',*COUNTERS)

def stamp(stat):return [stat.st_size,stat.st_mtime_ns]

def signature(task):
    return digest(dict(sampling_hash=task['document']['sampling_hash'],folder=task['relative_folder'],
        chunks_deleted=task['chunks_deleted'],points=[{k:p.get(k) for k in ('code_hash','snr_index','next_chunk','temporal',*TOTALS,*(['measurements'] if 'measurements' in p else []))} for p in task['points']]))

def summary(meta):return {k:meta[k] for k in (*TOTALS,'start_frame','temporal_after','measurements') if k in meta}

def inventory(folder):
    """One enumeration per shared code group, using Windows directory metadata."""
    value={}
    if folder.exists():
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.startswith('task_') and entry.name.endswith(('.json','.npz','.psg')) and entry.is_file():
                    value[entry.name]=stamp(entry.stat())
    return value

class Cancelled(Exception):pass
class LayoutChanged(Exception):pass

class Verification:
    def __init__(self,store):
        self.store=store;self.lock=threading.RLock();self.cancel=threading.Event()
        self.warm={};self.receipts={};self.dirty=set()
        self.state=dict(status='idle',mode=None,origin=None,tasks_total=0,tasks_done=0,chunks_total=0,chunks_done=0,
            reused=0,metadata_read=0,archives_checked=0,current_task=None,current_name=None,errors=[],started_at=None,finished_at=None)

    def snapshot(self):
        with self.lock:
            result=deepcopy(self.state)
        result['elapsed_seconds']=max(0,(result['finished_at'] or time.time())-result['started_at']) if result['started_at'] else 0
        return result

    def ready(self,task):
        with self.lock:return self.receipts.get(task['id'])==signature(task)

    def invalidate(self,identity):
        with self.lock:self.receipts.pop(identity,None)

    def cache_path(self,identity):return self.store.root/'.cache'/'verification'/f'{identity}.json'

    def read_cache(self,task):
        with self.lock:
            if task['id'] in self.warm:return deepcopy(self.warm[task['id']])
        try:
            value=json.loads(self.cache_path(task['id']).read_text(encoding='utf-8'))
            checksum=value.pop('checksum')
            if checksum!=digest(value) or value['version']!=CACHE_VERSION or value['sampling_hash']!=task['document']['sampling_hash'] or value['folder']!=task['relative_folder']:return None
            if not isinstance(value['entries'],list):return None
            return value
        except (OSError,ValueError,KeyError,TypeError):return None

    def persist(self,identity):
        with self.lock:
            value=deepcopy(self.warm.get(identity))
            if value is None:return
        atomic_json(self.cache_path(identity),dict(value,checksum=digest(value)))
        with self.lock:self.dirty.discard(identity)

    def flush(self):
        with self.lock:identities=list(self.dirty)
        for identity in identities:
            try:self.persist(identity)
            except OSError as exc:self.store.event(identity,'verification_cache','校验缓存保存失败，可重新构建：'+str(exc),level='warning',category='storage')

    def note_commit(self,task,meta,record,point):
        """Publication validated the counts and hashed the archive. O(1) in memory."""
        identity=task['id']
        with self.lock:
            cache=self.warm.get(identity)
            if cache is None or len(cache['entries'])!=meta['chunk']:return
            name=record.path.name
            part=cache.setdefault('segments',{}).setdefault(name,dict(records=[],torn=False))
            part.update(stamp=stamp(record.path.stat()))
            part['records'].append([record.metadata_size,record.archive_size,record.metadata_hash.hex()])
            cache['entries'].append(dict(segment=name,stats=summary(meta),full=True))
            updated=deepcopy(task);updated['points']=[point]
            self.receipts[identity]=signature(updated);self.dirty.add(identity)

    @staticmethod
    def validate_meta(meta,task,index):
        p=task['points'][0];document=task['document']
        if meta['task_id'] not in (task['id'],task.get('chunk_owner_id',task['id']),*task.get('chunk_owner_ids',[])) or (meta['code_hash'],meta['snr_index'],meta['chunk'])!=(p['code_hash'],p['snr_index'],index):raise ValueError('断点批次身份或顺序错误')
        if meta['sampling_hash']!=document['sampling_hash'] or meta['kernel_sha256']!=document['kernel_sha256']:raise ValueError('断点采样参数或译码器不匹配')
        frames=integer(meta['frames'],'chunk 帧数',1,task['config']['chunk_size']);integer(meta['errors'],'chunk 错误数',0,frames)
        if 'measurements' in meta or task['config'].get('outputs'):
            from .measurements import validate as validate_measurements
            validate_measurements(meta,task['config'])
        seconds=meta['seconds']
        if not isinstance(seconds,(float,int)) or not math.isfinite(seconds) or seconds<0:raise ValueError('chunk 耗时无效')
        if not isinstance(meta.get('archive_sha256'),str) or len(meta['archive_sha256'])!=64 or any(c not in '0123456789abcdef' for c in meta['archive_sha256']):raise ValueError('chunk 归档哈希无效')
        if 'bit_errors' in meta:
            if meta['ber_frames']!=frames or meta['bit_total']!=frames*task['codes'][0]['N' if task['config']['decoder']=='hard_bits' else 'payload']:raise ValueError('BER 分母无效')
            integer(meta['bit_errors'],'BER 位错误数',0,meta['bit_total'])
        if 'scl_frames' in meta:
            if meta.get('scl_diagnostics_version')!=1 or meta['scl_frames']!=frames or meta['scl_errors']!=meta['errors'] or meta['scl_pruned']+meta['scl_competition']!=meta['errors']:raise ValueError('SCL 诊断计数无效')
            for k in COUNTERS[1:]:integer(meta[k],k,0,meta['errors'])

    @staticmethod
    def validate_archive(archive,meta,task):
        if file_sha(archive)!=meta['archive_sha256']:raise ValueError('断点 npz 哈希不一致')
        return Verification.validate_arrays(archive,meta,task)

    @staticmethod
    def validate_arrays(archive,meta,task):
        with np.load(archive,allow_pickle=False) as packed:
            flags=np.unpackbits(packed['packed_errors'],bitorder='little')[:meta['frames']]
            if int(packed['frames'])!=meta['frames'] or len(flags)!=meta['frames'] or int(flags.sum())!=meta['errors']:raise ValueError('断点错误位图与计数不一致')
            if 'bit_errors' in meta:
                counts=packed['bit_errors']
                if counts.dtype!=np.uint32 or counts.shape!=(meta['frames'],) or int(counts.sum())!=meta['bit_errors'] or np.any(counts>task['codes'][0]['N' if task['config']['decoder']=='hard_bits' else 'payload']):raise ValueError('BER 断点计数不一致')
            if 'scl_frames' in meta:validate(packed['scl_errors'],meta,flags,task['codes'][0]['N'],task['config']['list_size'])
            return flags

    def audit(self,identity,mode='fast',files=None,progress=None):
        try:
            task=self.store.get_task(identity)
            if task.get('archive'):
                from .frame_archive import verify_archived
                def update(phase,done,total):
                    if self.cancel.is_set() and progress:raise Cancelled()
                    if progress:progress(done,total,dict(reused=0,metadata_read=done,archives_checked=done if task['archive']['mode']=='compressed' else 0))
                result=verify_archived(self.store,task,update)
                update('verify',result['chunks'],result['chunks'])
                return dict(task_id=identity,mode=mode,**result)
            return self._audit(identity,mode,files,progress)
        except LayoutChanged:
            # A compaction activates only once per task. Retry on its new
            # immutable prefix without failing a queued simulation.
            return self._audit(identity,mode,None,progress)

    def _audit(self,identity,mode,files,progress):
        if mode not in ('fast','full'):raise ValueError('校验模式应为 fast 或 full')
        with self.store.lock:
            task=self.store.get_task(identity)
            if task['chunks_deleted']:raise ValueError('此任务已删除 chunks，保留统计结果但不能续跑')
            folder=self.store.task_dir(identity)/'chunks'
            generation=self.store._chunk_layout_generation.get(identity,0)
        check_config(task['config'])
        if task['document']['kernel_sha256']!=kernel_for(task['config'],task['document']['codes']):raise ValueError('译码器二进制已变更，不能混合断点样本')
        files=inventory(folder) if files is None else files
        receipt=packed_receipt(folder,identity)
        names=sorted(n for n in files if n.startswith(identity+'_') and n.endswith('.json'))
        if receipt:
            if receipt['sampling_hash']!=task['document']['sampling_hash']:
                raise ValueError('整理凭据的采样快照不一致')
            if any(not n[len(identity)+1:-5].isdigit() or int(n[len(identity)+1:-5])>=receipt['chunks'] for n in names):
                raise ValueError('整理前缀以外出现重复的旧格式批次')
            names=[]
        previous=self.read_cache(task)
        old=previous if mode=='fast' else None
        physical=[]
        for filename in files:
            if filename.startswith(identity+'_') and filename.endswith('.psg'):
                match=_NAME.fullmatch(filename)
                if not match:raise ValueError('无效的分段文件名')
                physical.append((int(match[2]), int(match[3]), folder/filename))
        physical.sort()
        if receipt:
            prefix=packed_files(folder,identity,receipt)
            files=dict(files)
            files.update({path.name:stamp(path.stat()) for _,_,path in prefix})
            physical=prefix+physical
        trusted={name:part for name,part in (old or {}).get('segments',{}).items() if files.get(name)==part['stamp']}
        # Always inspect the active tail; cached headers are only used for sealed files.
        closed={k:v for k,v in trusted.items() if physical and k!=physical[-1][2].name}
        catalog=SegmentCatalog(folder,identity,physical,closed)
        if catalog.first is not None and catalog.first!=len(names):raise ValueError('分段和旧格式批次存在缺口或重复')
        total=catalog.next_index if catalog.next_index is not None else len(names)
        if total<max(task['points'][0]['next_chunk'],len(previous['entries']) if previous else 0):raise ValueError('已提交 chunks 的末尾缺失，拒绝缩短历史样本')
        entries=[];stats=dict(code_hash=task['points'][0]['code_hash'],snr_index=0,frames=0,errors=0,seconds=0.,next_chunk=total)
        counters=dict(reused=0,metadata_read=0,archives_checked=0)
        for index in range(total):
            if self.cancel.is_set():raise Cancelled('校验已取消，历史样本保留')
            record=catalog.record(index)
            name=record.path.name
            cached=old['entries'][index] if old and index<len(old['entries']) else None
            if record.start<0:
                if names[index]!=name:raise ValueError('断点批次存在缺口或文件名错误')
                archive_name=name[:-5]+'.npz'
                if archive_name not in files or files[archive_name][0]<=0:raise ValueError('已提交 chunk 缺少 npz 或文件为空')
                location=dict(marker=files[name],archive=files[archive_name])
                same=bool(cached and all(cached.get(k)==v for k,v in location.items()))
            else:
                location=dict(segment=name)
                same=bool(cached and cached.get('segment')==name and name in trusted)
            tail=index>=max(0,total-2)
            deep=mode=='full' or tail or (cached is not None and not same)
            flags = None
            if same and not deep:
                item=deepcopy(cached);part=item['stats'];counters['reused']+=1
            else:
                meta=record.metadata()
                self.validate_meta(meta,task,index);counters['metadata_read']+=1
                if deep:
                    flags=self.validate_arrays(io.BytesIO(record.archive_bytes(meta)),meta,task);counters['archives_checked']+=1
                if record.start<0 and (stamp(record.path.stat())!=files[name] or stamp(record.path.with_suffix('.npz').stat())!=files[archive_name]):raise ValueError('校验期间 chunk 被修改，请停止修改后重试')
                part=summary(meta);item=dict(**location,stats=part,full=deep or bool(cached and same and cached.get('full')))
            channel = task['config'].get('channel') or {}
            if channel.get('sampler') in ('flat_coherent_iq_v2','plugin_v1','iq_chain_v1','reference_llr_v1') and part.get('start_frame') != stats['frames']:
                raise ValueError('时变/QPSK 断点的绝对帧位置不连续')
            size = episode_size(task['config'])
            if size > 1:
                after = part.get('temporal_after')
                validate_state(after,stats['frames']+part['frames'],stats['errors']+part['errors'],size)
                if flags is not None and consume(stats.get('temporal'), flags, stats['frames'], size) != after:
                    raise ValueError('时变片段二阶统计与断点位图不一致')
                stats['temporal'] = after
            if 'measurements' in part:
                from .measurements import merge
                merge(stats,part)
            for k in TOTALS:
                if k in part:stats[k]=stats.get(k,0)+part[k]
            entries.append(item)
            if progress:progress(index+1,total,counters)
        segments={}
        for segment in catalog.parts:
            name=segment.path.name
            if stamp(segment.path.stat())!=files[name]:raise ValueError('校验期间分段被修改，请重试')
            segments[name]=dict(stamp=files[name],torn=segment.torn,records=[
                [r.metadata_size,r.archive_size,r.metadata_hash.hex()] for r in segment.records])
        cache=dict(version=CACHE_VERSION,sampling_hash=task['document']['sampling_hash'],folder=task['relative_folder'],entries=entries,segments=segments)
        with self.store.lock:
            current=self.store.get_task(identity)
            if self.store._chunk_layout_generation.get(identity,0)!=generation:
                raise LayoutChanged()
            if current['document']['sampling_hash']!=task['document']['sampling_hash'] or current['relative_folder']!=task['relative_folder'] or current['chunks_deleted']:raise ValueError('校验期间任务采样条件或存储位置发生改变')
            if signature(current)!=signature(task):raise ValueError('校验期间任务统计发生改变，请重试')
            if stats['frames']>current['cap']:raise ValueError('已提交 chunks 的真实帧数超过当前预算，请增加预算后重试')
            # Existing sample files are never rewritten; only derived metadata/cache.
            if any(current['points'][0].get(k)!=v for k,v in stats.items()) or any(k in current['points'][0] and k not in stats for k in ('bit_errors','ber_frames','bit_total','measurements',*COUNTERS)):
                self.store.update_task(identity,points=[stats])
            current=self.store.get_task(identity)
            self.store._segments[identity]=catalog
            with self.lock:self.warm[identity]=cache;self.receipts[identity]=signature(current);self.dirty.add(identity)
        try:self.persist(identity)
        except OSError as exc:self.store.event(identity,'verification_cache','校验缓存保存失败，可重新构建：'+str(exc),level='warning',category='storage')
        self.store.event(identity,'audit',('完整' if mode=='full' else '增量')+'校验通过；复用 '+str(counters['reused'])+' 个缓存批次，核验 '+str(counters['archives_checked'])+' 个归档',category='storage',details=counters)
        return dict(task_id=identity,mode=mode,chunks=total,**counters)

    def batch(self,identities,mode='fast',origin='startup',output=None):
        with self.lock:
            self.state.update(status='running',mode=mode,origin=origin,tasks_total=len(identities),tasks_done=0,
                chunks_total=0,chunks_done=0,reused=0,metadata_read=0,archives_checked=0,errors=[],started_at=time.time(),finished_at=None)
        groups={};results={};last_print=0
        try:
            for identity in identities:
                if self.cancel.is_set():raise Cancelled()
                def progress(done,n,counters):
                    nonlocal last_print
                    with self.lock:
                        self.state.update(chunks_done=base['chunks_done']+done,**{k:base[k]+v for k,v in counters.items()})
                        state=self.snapshot()
                    if output and time.monotonic()-last_print>=1:
                        output(state);last_print=time.monotonic()
                try:
                    task=self.store.get_task(identity);folder=self.store.task_dir(identity)/'chunks'
                    if folder not in groups:groups[folder]=inventory(folder)
                    total=task['points'][0]['next_chunk']
                    with self.lock:
                        self.state.update(current_task=identity,current_name=task['name']);self.state['chunks_total']+=total
                        base={k:self.state[k] for k in ('chunks_done','reused','metadata_read','archives_checked')}
                    results[identity]=self.audit(identity,mode,groups[folder],progress)
                    with self.lock:self.state['chunks_total']+=results[identity]['chunks']-total
                except Cancelled:raise
                except Exception as exc:
                    self.invalidate(identity);results[identity]=dict(error=str(exc))
                    with self.lock:self.state['errors'].append(dict(task_id=identity,error=str(exc)))
                    self.store.event(identity,'verification_failed',str(exc),level='error',category='storage')
                with self.lock:self.state['tasks_done']+=1
            with self.lock:self.state.update(status='failed' if self.state['errors'] else 'completed',finished_at=time.time(),current_task=None,current_name=None)
        except Cancelled:
            with self.lock:self.state.update(status='cancelled',finished_at=time.time(),current_task=None,current_name=None)
        finally:
            if output:output(self.snapshot())
        return results
