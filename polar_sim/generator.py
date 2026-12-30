"""Deterministic Polar/PAC rate-profile construction with explicit conventions."""
import math
import json
from pathlib import Path
from .ga import means
from .model import integer, normalize_code


def generate(raw):
    if not isinstance(raw,dict):raise ValueError('生成参数应为 JSON 对象')
    if raw.get('design','polar_design')!='polar_design' or raw.get('family')=='ldpc':
        from .programs import design_code
        return design_code(raw)
    n=integer(raw.get('N',1024),'N',2,16384)
    if n & (n-1):raise ValueError('N 必须是 2 的幂')
    payload=integer(raw.get('payload',512),'payload',1,n)
    crc=raw.get('crc')
    if crc is not None and not isinstance(crc,dict):raise ValueError('CRC 应为对象或 null')
    k=payload+(integer(crc.get('width'),'CRC width',1,32) if crc else 0)
    if k>n:raise ValueError('payload + CRC width 不能超过 N')
    family=raw.get('family','polar')
    if family not in ('polar','pac','polar_subcode','ebch'):raise ValueError('请选择零冻结、PAC 简写、动态冻结表达式或 eBCH 模板')
    if family=='ebch':
        from .ebch import parameters
        _,_,_,_,dimension=parameters(n,raw.get('ebch_distance',28),raw.get('ebch_polynomial'))
        if k>dimension:raise ValueError(f'eBCH 母码维数仅为 {dimension}，目标 K={k}（含 CRC）超出；请降低设计距离或信息位数')
        if type(raw.get('bit_reversal',False)) is not bool:raise ValueError('bit_reversal 必须是布尔值')
    method=raw.get('method','ga' if family=='ebch' else 'rm_pw' if family=='pac' else 'pw')
    try:beta=float(raw.get('beta',2**.25))
    except (TypeError,ValueError):raise ValueError('PW beta 应为有效数字') from None
    if not math.isfinite(beta) or not 1<=beta<=4:raise ValueError('PW beta 应在 1～4 之间')
    weights=[sum(((i>>j)&1)*beta**j for j in range(n.bit_length()-1)) for i in range(n)]
    construction=dict(method=method,indexing='zero_based_natural_polar_input',tie_break='larger_index_first')
    if method in ('pw','rm_pw'):
        ranking=sorted(range(n),key=lambda i:(i.bit_count() if method=='rm_pw' else 0,weights[i],i),reverse=True)
        construction['beta']=beta
    elif method=='bec':
        try:erasure=float(raw.get('erasure_probability',.5))
        except (TypeError,ValueError):raise ValueError('BEC 擦除概率应为有效数字') from None
        if not 0<erasure<1:raise ValueError('BEC 擦除概率应在 0～1 之间')
        values=[erasure]
        while len(values)<n:values=[v for z in values for v in (2*z-z*z,z*z)]
        ranking=sorted(range(n),key=lambda i:(values[i],-weights[i],-i))
        construction['erasure_probability']=erasure
    elif method in ('ga','rm_ga'):
        try:snr=float(raw.get('design_snr_db',2.))
        except (TypeError,ValueError):raise ValueError('设计 Eb/N0 应为有效数字') from None
        if not math.isfinite(snr) or not -20<=snr<=40:raise ValueError('设计 Eb/N0 应在 -20～40 dB')
        values=means(n,payload/n,snr)
        ranking=sorted(range(n),key=lambda i:(i.bit_count() if method=='rm_ga' else 0,values[i],i),reverse=True)
        construction.update(design_EbN0_dB=snr,initial_llr_mean=4*(payload/n)*10**(snr/10),phi='numerical_integral',channel='BI-AWGN',rate_convention='payload/N')
    elif method=='5g':
        if n not in (32,64,128,256,512,1024):raise ValueError('5G Polar 母码长度应为 32、64、128、256、512、1024；具体信道还受 n_max 限制')
        table=json.loads((Path(__file__).parent/'nr_reliability.json').read_text(encoding='utf-8'))
        ranking=list(reversed([i for i in table['least_to_most_reliable'] if i<n]))
        construction.update(standard=table['standard'],table='5.3.1.2-1',scope='universal_mother_reliability_only',full_nr_chain=False,unsupported=['channel-specific frozen-set exclusions','input/coded-bit interleaving','parity-check bits','CRC attachment/masking rules','rate matching','channel-specific mother-length selection'])
    else:raise ValueError('method 应为 pw、rm_pw、bec、ga、rm_ga 或 5g')
    code=dict(N=n,K=k,payload=payload,profile=sorted(ranking[:k]),family=family,crc=crc,
              name=raw.get('name') or f'{family.upper()} N{n} K{k} {method}'+(f' CRC{crc["width"]}' if crc else '')+(' SYS' if raw.get('systematic') else ''),description=raw.get('description',''),
              systematic=raw.get('systematic',False),bit_reversal=raw.get('bit_reversal',False),
              metadata={'construction':construction})
    if family=='pac':code['pac_generator']=raw.get('pac_generator',[1,0,1,1,0,1,1])
    elif family=='polar_subcode':
        code['expressions']=raw.get('expressions','')
    elif family=='ebch':
        if raw.get('expressions') or raw.get('pac_generator') is not None:raise ValueError('eBCH 模板使用母码约束，不能同时叠加 PAC 或自定义表达式；生成后可在编辑器中修改')
        from .ebch import compile_parent
        profile,support,details=compile_parent(raw,n,k,ranking,raw.get('bit_reversal',False))
        code.update(family='polar_subcode',profile=profile,support=support)
        code['metadata']['construction'].update(details)
        if not raw.get('name'):code['name']=f'eBCH Polar N{n} K{k} d≥{details["design_distance"]} {method}'+(f' CRC{crc["width"]}' if crc else '')+(' SYS' if raw.get('systematic') else '')
    if method=='5g':construction['profile_reusable_for_any_causal_code']=True
    if raw.get('systematic_positions') is not None:code['systematic_positions']=raw['systematic_positions']
    result=normalize_code(code)
    if family=='ebch':result['metadata']['construction']['distance_certificate']=dict(valid_for_code_hash=result['code_hash'],distance_lower_bound=details['design_distance'],proof='subspace of homogeneous extended BCH moment checks; Vandermonde excludes weights 1 through d-1')
    from .programs import resolve,pin
    result['metadata']['design'] = pin(resolve('design','polar_design',raw.get('design_version')))
    return result
