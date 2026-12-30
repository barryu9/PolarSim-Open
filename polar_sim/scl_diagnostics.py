"""Sparse per-error records; missing old diagnostics stay unknown."""
import numpy as np

VERSION=1
RECORD_DTYPE=np.dtype([
    ('frame','<u8'),('cause','u1'),('first_pruned_bit','<i4'),('flags','u1'),('valid_paths','<u2'),
    ('selected_pm','<f8'),('truth_pm','<f8'),
    ('selected_log_likelihood_ratio','<f8'),('best_valid_log_likelihood_ratio','<f8')])
COUNTERS=('scl_frames','scl_errors','scl_pruned','scl_competition','scl_ml_higher_than_truth',
          'scl_metric_misselection','scl_selected_ml_higher','scl_pm_ties','scl_crc_empty_list')
FLAG_FIELDS=((1,'scl_ml_higher_than_truth'),(2,'scl_metric_misselection'),
             (4,'scl_selected_ml_higher'),(8,'scl_pm_ties'),(16,'scl_crc_empty_list'))

def records(flags,diagnostics,scores,likelihood_scale=1.):
    indices=np.flatnonzero(flags)
    result=np.empty(len(indices),dtype=RECORD_DTYPE)
    result['frame']=indices
    for i,field in enumerate(('cause','first_pruned_bit','flags','valid_paths')):
        result[field]=diagnostics[indices,i]
    for i,field in enumerate(('selected_pm','truth_pm','selected_log_likelihood_ratio','best_valid_log_likelihood_ratio')):
        result[field]=scores[indices,i]*(likelihood_scale if i>=2 else 1.)
    return result

def summarize(items,frames):
    value=dict(scl_frames=int(frames),scl_errors=len(items),
        scl_pruned=int(np.count_nonzero(items['cause']==1)),
        scl_competition=int(np.count_nonzero(items['cause']==2)))
    for flag,field in FLAG_FIELDS:value[field]=int(np.count_nonzero(items['flags']&flag))
    return value

def accumulate(point,result):
    if 'scl_frames' in result:
        for field in COUNTERS:point[field]=point.get(field,0)+result[field]

def truncate(result,frames):
    if 'scl_records' in result:
        items=result['scl_records'];items=items[items['frame']<frames]
        result.update(scl_records=items,**summarize(items,frames))

def validate(items,metadata,fer,n,list_size):
    if metadata.get('scl_diagnostics_version')!=VERSION:raise ValueError('未知 SCL 诊断格式')
    if items.dtype!=RECORD_DTYPE or items.ndim!=1:raise ValueError('SCL 错误记录格式不一致')
    if not np.array_equal(items['frame'],np.flatnonzero(fer)):raise ValueError('SCL 记录未精确覆盖错误帧')
    cause,pruned,flags=items['cause'],items['first_pruned_bit'],items['flags']
    if np.any((cause!=1)&(cause!=2)) or np.any((cause==1)&((pruned<0)|(pruned>=n))) or np.any((cause==2)&(pruned!=-1)):
        raise ValueError('SCL 剪枝位置与错误主因不一致')
    if np.any(flags>31) or np.any((flags&8!=0)&(cause!=2)) or np.any(items['valid_paths']>list_size):raise ValueError('SCL 诊断标志无效')
    if np.any((flags&16!=0)!=(items['valid_paths']==0)):raise ValueError('SCL CRC 空列表标志不一致')
    if not np.all(np.isfinite(items['selected_pm'])) or not np.all(np.isfinite(items['selected_log_likelihood_ratio'])):raise ValueError('SCL 选中路径的度量无效')
    if not np.all(np.isfinite(items['truth_pm'][cause==2])) or not np.all(np.isnan(items['truth_pm'][cause==1])):raise ValueError('SCL 发送路径度量无效')
    legal=items['valid_paths']>0
    if not np.all(np.isfinite(items['best_valid_log_likelihood_ratio'][legal])) or not np.all(np.isnan(items['best_valid_log_likelihood_ratio'][~legal])):raise ValueError('SCL 合法列表似然无效')
    expected=summarize(items,len(fer))
    if any(metadata.get(k)!=v for k,v in expected.items()):raise ValueError('SCL 错误记录与累计计数不一致')

