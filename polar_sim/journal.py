"""Bounded reverse reads of append-only UTF-8 journals; no database or full scan."""
import json

MAX_SCAN_BYTES=512*1024


def read_page(path,*,cursor=None,limit=25,level='',category='',query='',task_id=''):
    if level not in ('','info','warning','error'):raise ValueError('日志级别无效')
    if category not in ('','task','progress','configuration','storage','lifecycle'):raise ValueError('日志分类无效')
    if not isinstance(query,str) or len(query)>200:raise ValueError('日志搜索最多 200 字符')
    if not 1<=limit<=100:raise ValueError('日志页大小应为 1～100')
    if cursor is not None and cursor<0:raise ValueError('日志游标无效')
    try:
        with path.open('rb') as stream:
            stream.seek(0,2);size=stream.tell();end=min(size,cursor) if cursor is not None else size
            start=max(0,end-MAX_SCAN_BYTES);stream.seek(start);data=stream.read(end-start)
    except FileNotFoundError:
        return dict(items=[],next_cursor=None,has_more=False,scanned_bytes=0)
    parts=data.splitlines(keepends=True);position=start;lines=[]
    for i,part in enumerate(parts):
        # At a window boundary skip the possibly partial line; the next page reads it.
        if not (start and i==0):lines.append((position,part))
        position+=len(part)
    next_cursor=lines[0][0] if lines else start
    values=[];q=query.casefold()
    for offset,line in reversed(lines):
        next_cursor=offset
        try:value=json.loads(line)
        except (ValueError,UnicodeDecodeError):continue
        if not isinstance(value,dict):continue
        if level and value.get('level')!=level:continue
        if category and value.get('category')!=category:continue
        if task_id and value.get('task_id')!=task_id:continue
        if q and q not in ' '.join(str(value.get(k,'')) for k in ('message','sequence_name','task_name','kind','task_id','sequence_id')).casefold():continue
        values.append(value)
        if len(values)==limit:break
    return dict(items=values,next_cursor=next_cursor if next_cursor>0 else None,
                has_more=next_cursor>0,scanned_bytes=len(data))
