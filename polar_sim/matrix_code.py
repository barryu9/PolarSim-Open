"""GF(2) row-space conversion, systematic message maps and bit-reversal."""
import re
import numpy as np

def reverse_indices(n):
    width=n.bit_length()-1
    return [int(f'{i:0{width}b}'[::-1],2) for i in range(n)]

def polar_transform(rows):
    result=np.array(rows,dtype=np.uint8,copy=True)
    step=1
    while step<result.shape[-1]:
        for start in range(0,result.shape[-1],step*2):
            result[...,start:start+step]^=result[...,start+step:start+step*2]
        step*=2
    return result

def parse_matrix(value):
    if isinstance(value,str):
        match=re.search(r'Code length\s+(\d+)',value,re.I)
        n=int(match[1]) if match else None
        dim=re.search(r'Code dimension\s+(\d+)',value,re.I)
        if 'SC aimed precoding matrix Z' in value:
            value=value.split('SC aimed precoding matrix Z',1)[1]
        rows=[]
        for line in value.splitlines():
            if not line.strip():continue
            tokens=line.split()
            if not all(t in ('0','1') for t in tokens):
                if rows:break
                continue
            rows.append([int(t) for t in tokens])
        if n and any(len(row)!=n for row in rows):raise ValueError('矩阵列数与 Code length 不符')
        if dim and len(rows)!=int(dim[1]):raise ValueError('矩阵行数与 Code dimension 不符')
    else:rows=value
    if not isinstance(rows,list) or not rows or not isinstance(rows[0],list):raise ValueError('预编码矩阵应为 K×N 二进制数组或矩阵文本')
    k,n=len(rows),len(rows[0])
    if not 2<=n<=16384 or n&(n-1) or not 1<=k<=n:raise ValueError('矩阵应为 K×N，N 是 2 的幂，K≤N')
    if any(len(row)!=n or any(type(v) is not int or v not in (0,1) for v in row) for row in rows):raise ValueError('矩阵行宽必须一致，元素只能为整数 0/1')
    return np.asarray(rows,dtype=np.uint8)

def causal_from_matrix(matrix):
    """Greedy independent columns are causal free positions; other columns expand in them."""
    matrix=parse_matrix(matrix) if not isinstance(matrix,np.ndarray) else matrix
    k,n=matrix.shape;basis={};profile=[];support={}
    for j in range(n):
        value=sum(int(matrix[i,j])<<i for i in range(k));mask=0
        while value:
            pivot=(value&-value).bit_length()-1
            if pivot not in basis:
                basis[pivot]=(value,mask^(1<<j));profile.append(j);break
            old,expression=basis[pivot];value^=old;mask^=expression
        if not value and mask:support[str(j)]=[i for i in profile if mask>>i&1]
    if len(profile)!=k:raise ValueError('矩阵不满行秩，不能定义指定维数的码')
    return dict(N=n,K=k,profile=profile,support=support)

def generator_matrix(code):
    profile=code['profile'];positions={p:i for i,p in enumerate(profile)}
    u=np.zeros((len(profile),code['N']),dtype=np.uint8)
    for j in range(code['N']):
        if j in positions:u[positions[j],j]=1
        else:
            for i in code['support'].get(str(j),[]):u[:,j]^=u[:,i]
    output=polar_transform(u)
    return output[:,reverse_indices(code['N'])] if code.get('bit_reversal',False) else output

def message_map(code):
    k=code['K']
    if not code.get('systematic',False):return np.eye(k,dtype=np.uint8)
    matrix=generator_matrix(code)
    positions=code.get('systematic_positions')
    if positions is None:
        positions=code['profile']
        try:causal_from_matrix(matrix[:,positions])
        except ValueError:positions=causal_from_matrix(matrix)['profile']
    if len(positions)!=k or len(set(positions))!=k or any(type(i) is not int or not 0<=i<code['N'] for i in positions):raise ValueError('systematic_positions 必须是 K 个不同的输出码位索引')
    mapping=matrix[:,positions].T
    # Full rank guarantees the systematic message is a bijection of free u bits.
    basis={}
    for row in mapping:
        value=sum(int(b)<<i for i,b in enumerate(row))
        while value:
            p=(value&-value).bit_length()-1
            if p not in basis:basis[p]=value;break
            value^=basis[p]
    if len(basis)!=k:raise ValueError('指定系统位对应的子矩阵不可逆，请选择独立的 K 个输出位')
    code['systematic_positions']=list(positions)
    return mapping

def inverse_gf2(matrix):
    k=len(matrix);a=np.concatenate([np.array(matrix,dtype=np.uint8),np.eye(k,dtype=np.uint8)],axis=1)
    for j in range(k):
        candidates=np.flatnonzero(a[j:,j])
        if not len(candidates):raise ValueError('GF(2) 矩阵不可逆')
        p=j+int(candidates[0]);a[[j,p]]=a[[p,j]]
        for i in range(k):
            if i!=j and a[i,j]:a[i]^=a[j]
    return a[:,k:]

def encode_message(code,message):
    bits=np.asarray(message)
    if bits.ndim not in (1,2) or bits.shape[-1]!=code['K'] or not np.all((bits==0)|(bits==1)):raise ValueError('编码输入须含 K 个二进制位（包含 CRC）')
    bits=bits.astype(np.uint8)
    if code['family'] in ('ldpc','binary_linear'):
        from .linear_codes import encode
        return encode(code,bits)
    if code['family'].startswith('x_'):
        from .programs import custom_encode
        return custom_encode(code,bits)
    free=bits@inverse_gf2(message_map(dict(code))).T%2
    return free@generator_matrix(code)%2
