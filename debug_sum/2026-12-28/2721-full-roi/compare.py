from pathlib import Path
import csv,json,datetime,statistics
from PIL import Image
l=Path('logs/2026-12-28/2721-full-roi')
out=Path('temp2/2721/full_vs_person_20261228_110320-110326')
def save(name,header,rows):
 with (out/name).open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(header.split());w.writerows(rows)
def truth(n):
 if n<=1950:return 'worn'
 if 1954<=n<=1964 or 1966<=n<=1998:return 'bare'
 return 'excluded'
baseline=json.load(open(next(out.parent.glob('helmet*details.json'))))['events']
summary=[];resources=[];details=[];seen={}
for run in ['full1','person1','person2','full2']:
 d=l/run
 assert (d/'engines.sha256').read_bytes()==(l/'full1/engines.sha256').read_bytes()
 full=run.startswith('full')
 for k in 'ABCD':
  ini=(d/(k+'.ini')).read_text()
  assert 'scaling-filter=1' in ini and 'process-mode='+('1' if full else '2') in ini
 log=(d/'console.log').read_text()
 assert log.count(('pgie' if full else 'sgie')+'_config.txt sucessfully')==(5 if full else 4)
 times={int(x[1]):list(map(float,x[2:])) for x in map(str.split,log.splitlines()) if x and x[0]=='TIMING'}
 seconds=times[1900][1]-times[100][1]
 target=times[2012][1]-times[1937][1]
 pid=(d/'pid').read_text().strip()
 samples=[x for x in map(str.split,(d/'gpu.log').read_text().splitlines()) if len(x)>10 and x[2]==pid]
 def stamp(t):return datetime.datetime.fromtimestamp(t).strftime('%H:%M:%S')
 sm=[int(x[4]) for x in samples if stamp(times[100][0])<x[0]<=stamp(times[1900][0]) and x[4]!='-']
 assert len(sm)>15
 avg=statistics.mean(sm)
 resources.append([run,round(seconds,3),round(1800/seconds,2),round(target,3),round(75/target,2),len(sm),round(avg,2),max(int(x[10]) for x in samples),round((times[1900][2]-times[100][2])/seconds,2),round(seconds*avg*10/1800,3)])
 ev=json.load(open(d/(run+'_details.json')))['events']
 assert len(ev)==75
 rows=list(csv.DictReader(open(d/(run+'_person_boxes_abcd_conf.csv'),encoding='utf-8-sig')))
 assert len(rows)==175
 it=iter(rows)
 for a,e in zip(baseline,ev):
  assert a['video_pts_s']==e['video_pts_s'] and [(p['bbox'],p['conf']) for p in a['persons']]==[(p['bbox'],p['conf']) for p in e['persons']]
  with Image.open(d/e['image_file']) as im: im.verify()
  for p in e['persons']:
   r=next(it)
   for k,m in p['models'].items():
    v=m['violation_conf']
    assert r[k.lower()+'_violation_conf']==('' if v is None else f'{v:.4f}')
 for k in 'ABCD':
  vals=[];cnt=0;first=''
  for e in ev:
   n=e['frame_number'];t=truth(n)
   def fg(p):return (p['bbox'][0]+p['bbox'][2])/2>880
   ps=[p for p in e['persons'] if p['used_by_rule']]
   ms=[p['models'][k] for p in ps if fg(p)]
   hit=any(m['violation_conf'] is not None for m in ms)
   bg=any(p['models'][k]['violation_conf'] is not None for p in ps if not fg(p))
   score=max((m['head_conf'] or 0 for m in ms),default=0)
   if n==1956:target_score=score or ''
   cnt=max(0,cnt+(1 if hit or bg else -1))
   if cnt>=8 and not first:first=e['wall_time_hkt'].split()[1]
   vals.append((t,hit,bg))
   if run.endswith('1'):details.append([run,k,n,e['wall_time_hkt'],t,int(bool(ms)),score or '',int(hit),int(bg)])
  if run.endswith('2'):
   assert seen[run[:-1],k]==vals
   continue
  seen[run[:-1],k]=vals
  tp,fp=[sum(h for t,h,b in vals if t==label) for label in ('bare','worn')]
  assert sum(t=='bare' for t,h,b in vals)==44
  summary.append([run,k,target_score,tp,fp,44-tp,14-fp,round(tp/44,4),round(tp/(tp+fp),4) if tp+fp else '',round((tp+14-fp)/58,4),sum(h for t,h,b in vals),sum(b for t,h,b in vals),sum(h or b for t,h,b in vals),first])
save('accuracy.csv','run model head_1956 TP FP FN TN recall precision accuracy foreground_hits75 other_hits75 camera_hits75 simulated_first_HKT',summary)
save('resource.csv','run steady_s steady_fps target_s target_fps samples SM_pct peak_MiB CPU_cores estimated_SM_active_ms_per_frame',resources)
save('per_frame.csv','run model frame HKT foreground_label eligible_person head_conf foreground_hit other_hit',details)

