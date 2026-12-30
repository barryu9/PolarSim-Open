"""Install an earlier version, upgrade through its actual installer and resume old work."""
import argparse
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from polar_sim import __version__
from verify_upgrade_v180 import verify, ROOT

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from-version',default='1.8.0')
    args=parser.parse_args()
    old=args.from_version
    assert re.fullmatch(r'\d+\.\d+\.\d+',old)
    assert tuple(map(int,old.split('.')))<tuple(map(int,__version__.split('.')))
    tag='v'+__version__.replace('.','')
    with TemporaryDirectory(dir=ROOT,prefix=f'.{tag}-upgrade-') as tmp:
        os.environ['POLARSIM_PROGRAM_DIR']=str(Path(tmp)/'programs')
        result=verify(Path(tmp),0,old,__version__,True)
    result['fixtures_removed']=not Path(tmp).exists()
    report=ROOT/(tag+'_upgrade_from_'+old.replace('.','')+'.json')
    report.write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    print(json.dumps(result),flush=True)
