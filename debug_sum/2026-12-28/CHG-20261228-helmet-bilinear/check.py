import sys, json, subprocess, ast, time, datetime, re, hashlib
from pathlib import Path
b=Path(__file__).resolve().parent
def run(*args):return subprocess.check_output(args,text=True)
def compose(p):
 return json.loads(run('docker','compose','--project-directory',str(Path('deploy').resolve()),'-f',str(p),'--profile','split','config','--format','json'))
if sys.argv[1]=='test':
 old=compose('deploy/docker-compose.yml')
 new=compose(b/'after/deploy/docker-compose.yml')
 for n in 'ab':
  v=new['services']['detector-'+n]['volumes']
  entry=next(x for x in v if x['target']=='/app/tools/model_build.py')
  assert entry['read_only'] and entry['source']==str(Path('tools/model_build.py').resolve())
  v.remove(entry)
 assert old==new
 def render(p,name,attach):
  script=(b/p/'tools/model_build.py').read_text()
  compile(script,'model_build.py','exec')
  ns=dict(name=name,ver_key='helmet/1107-update',uid=3,operate_on_uid=1,num_classes=2,is_sgie_det=bool(attach),attach=attach,is_classify=False,TEMPLATES=Path('tools/templates'))
  import textwrap
  exec(textwrap.dedent(script[script.index('    tpl_name ='):script.index('    ini_path = out_dir /')]),ns)
  return ns['ini']
 for p in ['before','after']:
  assert render(p,'helmet','person')==(b/p/'deploy/generated/helmet/helmet/1107-update/sgie_config.txt').read_text()
 for args in [('smoke','person'),('helmet',None),('helmet','other')]:
  assert render('before',*args)==render('after',*args)
 print('compose, generator before/after, smoke, full, other OK')
 sys.exit()
for n in sys.argv[1:]:
 c='safety-detector-'+n
 assert run('docker','inspect','-f','{{.Id}} {{.Image}} {{.State.StartedAt}} {{.State.Status}}',c)==(b/(n+'.id')).read_text()
 j=json.load(open('deploy/runtime-'+n+'/status.json'))
 cams=j['cameras']
 on=[x for x in cams if x['online']]
 snap=dict(node=n,now=datetime.datetime.now().astimezone().isoformat(),pipeline=j['pipeline'],revision=j['config_revision'],started=j['started_at'],age=round(time.time()-datetime.datetime.fromisoformat(j['updated_at']).timestamp(),1),total=len(cams),online=len(on),fps=round(sum(x['fps'] or 0 for x in on),1),camera2721=[(x['online'],x['fps']) for x in cams if x['id']=='2721'],metrics=j['pipeline_metrics'])
 data=run('docker','exec',c,'sh','-c','d=$(ls -td /tmp/safety-configs-* | head -1); echo "$d"; for f in "$d"/*; do echo "---"; cat "$f"; done').split('---\n')
 configs=data[1:]
 helm=[x for x in configs if 'model-engine-file=/app/deploy/generated/helmet/helmet/1107-update/' in x]
 snap.update(folder=data[0].strip(),helmet=len(helm),linear=sum('\nscaling-filter=1\n' in x for x in helm),other_linear=sum('scaling-filter=1' in x for x in configs if x not in helm),ready=Path('deploy/runtime-'+n+'/ready').exists())
 print(json.dumps(snap))
 assert all('process-mode=2' in x and 'operate-on-gie-id=1' in x for x in helm)
