"""Small portable adapter for the bit-verified production FER C++ kernel."""
from collections import OrderedDict
import ctypes
import hashlib
import os
from pathlib import Path
import threading
import time

import numpy as np
import psutil
from . import _scl_fer_fast_cpp as native
from . import _scl_extended_cpp as native_extended
from . import _scl_metrics_cpp as native_metrics
from . import _scl_diagnostics_cpp as native_diagnostics
from .scl_diagnostics import records, summarize, RECORD_DTYPE, VERSION as DIAGNOSTICS_VERSION
from .model import native_design
METRICS_KERNEL_SHA256=hashlib.sha256(Path(native_metrics.__file__).read_bytes()).hexdigest()
DIAGNOSTICS_KERNEL_SHA256=hashlib.sha256(Path(native_diagnostics.__file__).read_bytes()).hexdigest()

_LOCAL = threading.local()
DECODER_FACTORIES = {}
DECODER_REGISTRY = {'scl_fast': dict(name='高效 SCL（C++ / float64 min-sum）', max_list_size=1024,
    releases_gil=True, crc_terminal_selection=True, max_crc_width=32, all_zero_fer=True,
    scl_error_diagnostics=True)}


def kernel_sha256(codes=None):
    if codes and any(c.get('systematic') or c.get('bit_reversal') for c in codes):
        return hashlib.sha256(Path(native_metrics.__file__).read_bytes()).hexdigest()
    if codes and any(c.get('crc') and c['crc']['width']>16 for c in codes):
        return hashlib.sha256(Path(native_extended.__file__).read_bytes()).hexdigest()
    return hashlib.sha256(Path(native.__file__).read_bytes()).hexdigest()


def high_qos():
    if os.name == 'nt':
        from ctypes import wintypes
        class State(ctypes.Structure):
            _fields_ = [('Version', wintypes.ULONG), ('ControlMask', wintypes.ULONG), ('StateMask', wintypes.ULONG)]
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.SetProcessInformation.restype = wintypes.BOOL
        state = State(1, 1, 0)
        # A performance hint: older Windows Server versions do not expose this information class.
        # Unsupported power-throttling control must not prevent decoding on those servers.
        return bool(kernel.SetProcessInformation(kernel.GetCurrentProcess(), 4, ctypes.byref(state), ctypes.sizeof(state)))


def worker_init(cpus):
    if cpus:
        psutil.Process().cpu_affinity(cpus)
    high_qos()
    _LOCAL.decoders = OrderedDict()


class SclFast:
    def __init__(self, code, list_size):
        self.code, self.list_size = code, list_size
        self.native=native_extended if code.get('crc') and code['crc']['width']>16 else native
        design = native_design(code)
        n, profile, columns = design['N'], design['profile'], design['columns']
        info = set(profile)
        actions = np.array([0 if j in info else 2 if c else 1 for j, c in enumerate(columns)], dtype=np.int8)
        supports = [[i for i in profile if c >> i & 1] for c in columns]
        expressions = np.full((n, max(1, max(map(len, supports)))), -1, dtype=np.int64)
        for j, row in enumerate(supports):
            expressions[j, :len(row)] = row
        llr_layer, bit_layer = np.zeros(n, dtype=np.int64), np.zeros(n, dtype=np.int64)
        for phi in range(n):
            psi = phi
            while psi and psi % 2 == 0:
                llr_layer[phi] += 1
                psi //= 2
            psi = phi//2
            while psi % 2 == 1:
                bit_layer[phi] += 1
                psi //= 2
        self.arguments = (n, 2**np.arange(n.bit_length(), dtype=np.int64), llr_layer, bit_layer,
                          actions, expressions)
        self.profile, self.weights = None, None
        if design.get('crc'):
            self.profile = np.ascontiguousarray(profile, dtype=np.int64)
            crc, value = design['crc'], 1
            self.weights = np.empty(len(profile), dtype=np.uint32 if crc['width']>16 else np.uint16)
            for i in range(len(profile)-1, -1, -1):
                self.weights[i] = value
                value <<= 1
                if value >> crc['width']:
                    value ^= crc['polynomial']
        from .matrix_code import message_map,reverse_indices
        mapping=message_map(dict(code))
        rows=[[profile[i] for i,v in enumerate(row) if v] for row in mapping]
        self.terminal=np.full((len(rows),max(1,max(map(len,rows)))),-1,dtype=np.int64)
        for i,row in enumerate(rows):self.terminal[i,:len(row)]=row
        self.stats_profile=self.profile
        self.stats_weights=self.weights.astype(np.uint32) if self.weights is not None else None
        if self.stats_weights is not None and code.get('systematic'):
            self.stats_weights=np.array([np.bitwise_xor.reduce(self.stats_weights[mapping[:,i].astype(bool)],initial=np.uint32(0)) for i in range(len(profile))],dtype=np.uint32)
        self.permutation=reverse_indices(n) if code.get('bit_reversal') else None

    def evaluate(self, llr, return_paths=False):
        return self.native.decode_fer(*self.arguments, np.ascontiguousarray(llr, dtype=np.float64), self.list_size,
            self.profile, self.weights, self.code['payload'], return_paths, 7)

    def errors(self, llr):
        if self.code.get('systematic') or self.code.get('bit_reversal'):return self.statistics(llr)[0]
        return self.evaluate(llr)

    def statistics(self,llr):
        if self.permutation is not None:llr=llr[:,self.permutation]
        return native_metrics.decode_stats(*self.arguments,np.ascontiguousarray(llr,dtype=np.float64),self.list_size,
            self.stats_profile,self.stats_weights,self.code['payload'],False,7,self.terminal)

    def diagnostics(self,llr):
        """Truth is the all-zero word. Scores use supplied channel LLR units."""
        if self.permutation is not None:llr=llr[:,self.permutation]
        return native_diagnostics.decode_stats(*self.arguments,np.ascontiguousarray(llr,dtype=np.float64),self.list_size,
            self.stats_profile,self.stats_weights,self.code['payload'],False,7,self.terminal)


def register_decoder(identity, factory, metadata):
    """Extension: factory(code,L), statistics(float64[M,N])->(bool[M],uint32[M])."""
    if identity in DECODER_FACTORIES or not callable(factory):
        raise ValueError('Decoder already registered or factory is not callable')
    if not metadata.get('all_zero_fer') or not metadata.get('max_list_size'):
        raise ValueError('Decoder must declare FER convention and list-size limit')
    DECODER_FACTORIES[identity] = factory
    DECODER_REGISTRY[identity] = dict(metadata)


DECODER_FACTORIES['scl_fast'] = SclFast


def _measure_decoder(decoder,llr,observations,offset,options):
    from .programs import PluginDecoder
    if isinstance(decoder,PluginDecoder):
        # Include adapter validation and typed observation generation. During
        # timed trials mutation could give later calls different input data.
        llr.setflags(write=False)
        def call():return decoder.statistics(llr,observations,offset)
    else:
        method=decoder.diagnostics if hasattr(decoder,'diagnostics') else decoder.statistics
        def call():return method(llr)
    if offset==0:
        for _ in range(options['warmup']):call()
    started=time.perf_counter_ns()
    result=call()
    duration=time.perf_counter_ns()-started
    for _ in range(options['repeats']-1):
        started=time.perf_counter_ns()
        repeat=call()
        duration+=time.perf_counter_ns()-started
        if not all(np.array_equal(a,b) for a,b in zip(result[:2],repeat[:2])):
            raise ValueError('对同一批次重复译码的 FER / BER 结果不一致')
    return result,duration


def run_chunk(task_id, code, config, snr_index, chunk, count, start_frame=None):
    started = time.perf_counter()
    if not hasattr(_LOCAL, 'decoders'):
        _LOCAL.decoders = OrderedDict()
    from .programs import PluginDecoder, channel_batches, check_config, decoder_key
    check_config(config)
    from .programs import check_codes
    check_codes(config,[code])
    key = code['code_hash'], decoder_key(config), config['list_size']
    if key not in _LOCAL.decoders:
        if config['decoder']=='scl_fast':
            decoder = DECODER_FACTORIES['scl_fast'](code, config['list_size'])
        elif config['decoder']=='hard_bits':
            from .signal_codec_v1 import BitComparison
            decoder=BitComparison()
        elif config['decoder']=='ldpc_minsum':
            from .linear_codes import MinSum
            decoder = MinSum(code,config['decoder_parameters'])
        else:
            decoder = PluginDecoder(config,code)
        _LOCAL.decoders[key] = decoder
        if len(_LOCAL.decoders) > 12:
            _LOCAL.decoders.popitem(last=False)
    _LOCAL.decoders.move_to_end(key)
    decoder = _LOCAL.decoders[key]
    channel = config.get('channel')
    if start_frame is None:
        start_frame = chunk*config['chunk_size']
    timing=config.get('timing')
    observations=None
    if timing or config.get('outputs'):
        from .measurements import Measurements
        observations=Measurements(config,count)
    draw = channel_batches(config,code,snr_index,chunk,start_frame,observations)
    flags = np.empty(count, dtype=bool)
    bit_errors=np.empty(count,dtype=np.uint32)
    error_records=[]
    # Drawing successive contiguous batches preserves the exact original RNG stream.
    for start in range(0, count, config['batch_size']):
        end = min(count, start+config['batch_size'])
        if timing:since=time.perf_counter_ns()
        llr = draw(start,end-start)
        if timing:
            channel_ns=time.perf_counter_ns()-since
            result,decode_ns=_measure_decoder(decoder,llr,observations,start,timing)
            if 'waveform' in config.get('programs',{}):
                observations.durations.append((end,decode_ns,draw.channel_ns,draw.waveform_ns))
            else:
                observations.durations.append((end,decode_ns,channel_ns))
        elif hasattr(decoder,'diagnostics'):
            result=decoder.diagnostics(llr)
        elif isinstance(decoder,PluginDecoder):
            result=decoder.statistics(llr,observations,start)
        else:
            result=decoder.statistics(llr)
        flags[start:end],bit_errors[start:end]=result[:2]
        if len(result)==4:
            fer,_,details,scores=result
            # Existing decoder LLRs are scaled by 1/(2R). Restore actual
            # BI-AWGN log likelihood ratios while preserving every PM decision.
            batch=records(fer,details,scores,2*code['payload']/code['N'])
            batch['frame']+=start;error_records.append(batch)
    extra={}
    if observations is not None:extra['_observations']=observations
    if channel and channel['sampler'] in ('flat_coherent_iq_v2','plugin_v1','iq_chain_v1','reference_llr_v1'):extra['start_frame'] = start_frame
    if hasattr(decoder,'diagnostics'):
        items=np.concatenate(error_records) if error_records else np.empty(0,dtype=RECORD_DTYPE)
        extra.update(scl_records=items,scl_diagnostics_version=DIAGNOSTICS_VERSION,
            scl_kernel_sha256=DIAGNOSTICS_KERNEL_SHA256,**summarize(items,count))
    return dict(task_id=task_id, code_hash=code['code_hash'], snr_index=snr_index, chunk=chunk,
        frames=count, errors=int(flags.sum()), packed=np.packbits(flags, bitorder='little'),
        bit_errors=int(bit_errors.sum()),packed_bit_errors=bit_errors,ber_frames=count,bit_total=count*code['N' if config['decoder']=='hard_bits' else 'payload'],
        metrics_kernel_sha256=DIAGNOSTICS_KERNEL_SHA256 if 'scl_records' in extra else config.get('programs',{}).get('decoder',{}).get('sha256',METRICS_KERNEL_SHA256),
        seconds=time.perf_counter()-started, worker_pid=os.getpid(), worker_thread=threading.get_ident(),**extra)
