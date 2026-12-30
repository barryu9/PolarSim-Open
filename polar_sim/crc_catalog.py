"""Degree-matched polynomial suggestions; CRC arithmetic remains zero-initialized GF(2)."""
from .model import integer

NR='https://www.etsi.org/deliver/etsi_ts/138200_138299/138212/18.03.00_60/ts_138212v180300p.pdf'
COMMON='https://www.mathworks.com/help/comm/ref/crcconfig.html'
OPTIONS={
    4:[('CRC-4 example',0x1f,COMMON)],
    6:[('5G NR CRC6',0x61,NR)],
    8:[('CRC-8 (x^8+x^2+x+1)',0x107,'https://www.mathworks.com/help/comm/ref/crcgenerate.html')],
    11:[('5G NR CRC11',0xe21,NR)],
    16:[('CRC-16-CCITT / NR CRC16',0x11021,NR),('CRC-16',0x18005,COMMON)],
    24:[('5G NR CRC24C (Polar)',0x1b2b117,NR),('5G NR CRC24A',0x1864cfb,NR),('5G NR CRC24B',0x1800063,NR)],
    32:[('CRC-32 polynomial',0x104c11db7,COMMON)]}

def suggestions(width):
    width=integer(width,'CRC width',1,32)
    options=OPTIONS.get(width,[])
    if not options:options=[('自定义起点（未作检错性能推荐）',(1<<width)|3, '')]
    return dict(width=width,options=[dict(name=name,polynomial=hex(poly),expression='+'.join('1' if i==0 else 'x' if i==1 else f'x^{i}' for i in range(width,-1,-1) if poly>>i&1),source=source) for name,poly,source in options],
        note='建议仅选择生成多项式；当前 CRC 使用初值 0、无反射、无最终 XOR。自定义多项式保留可编辑。')
