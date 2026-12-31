import datetime,sys,json,subprocess
from pathlib import Path
b=Path(__file__).resolve().parent
l=Path('logs/2026-12-28')/b.name
for n in sys.argv[1:]:
 s=json.loads(subprocess.check_output(['python3',str(b/'check.py'),n]))
 with (l/'observe.jsonl').open('a') as f:print(json.dumps(s),file=f)
 print(s)
 since=datetime.datetime.fromisoformat((l/(n+'.start')).read_text().strip()).astimezone(datetime.timezone.utc).isoformat()[:19]
 lines=[]
 import gzip
 files=[p for p in Path('deploy/logs').glob('server-'+n+'.*.log.gz') if p.stat().st_mtime>=(l/(n+'.start')).stat().st_mtime]
 files.append(Path('deploy/logs/server-'+n+'.log'))
 for line in (line for f in files for line in (gzip.open(f,'rt',errors='replace') if f.suffix=='.gz' else f.open(errors='replace'))):
  if line[10:29]<since:continue
  try: lines.append(json.loads(line)['text'])
  except (ValueError,KeyError): pass
 stats=dict(node=n,utc_start=since,groups=sum('inference group=' in x and 'helmet' in x for x in lines),started=sum('pipeline started process=' in x for x in lines),error=sum(' ERROR ' in x or 'Traceback' in x or ' CRITICAL ' in x for x in lines))
 print(stats)
 with (l/'startup.jsonl').open('a') as f:print(json.dumps(stats),file=f)
 assert stats['groups']==4 and stats['started']==1 and not stats['error']
 assert s['ready'] and s['pipeline']=='running' and s['age']<12 and s['helmet']==s['linear']==4 and s['other_linear']==0
 assert s['metrics']['dropped']==0 and s['fps']>0 and (n!='b' or s['camera2721'][0][1]>0)

