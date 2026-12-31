from pathlib import Path
import json,csv,datetime,statistics
l=Path('logs/2026-12-28/2662-full-vs-person')
o=Path('temp2/2662/full_vs_person_20261228')
old=json.load(open(o.parent/'helmet_abcd_20261228/events.json'))
def save(name,h,rows):
 with (o/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(h.split());w.writerows(rows)
modes=['full','person']
models='ABCD'
runs=[];perf=[]
for mode in modes:
 d=l/mode
 assert (d/'engines.sha256').read_bytes()==Path('logs/2026-12-28/2721-full-roi/full1/engines.sha256').read_bytes()
 for k in models:
  s=(d/(k+'.ini')).read_text()
  assert all(x in s for x in ['scaling-filter=1','process-mode='+('1' if mode=='full' else '2'),'pre-cluster-threshold=0.25'])
 ev=json.load(open(d/(mode+'_details.json')))['events']
 assert len(old)==len(ev)==4277
 runs.append(ev)
 for n,(e,a) in enumerate(zip(ev,old)):
  assert e['frame_number']==n==a['frame_number'] and e['video_pts_s']==a['video_pts_s']
  assert [(p['bbox'],p['conf']) for p in e['persons']]==[(p['bbox'],p['conf']) for p in a['persons']],n
  e['wall_time_hkt']=a['wall_time_hkt']
  e['image_file']=f'annotated/frame_{n:05d}.jpg'
 if mode=='full':json.dump(ev,open(o/'events.json','w'))
 else:print('changed raw frames from previous person run',sum(e['raw_boxes']!=a['raw_boxes'] for e,a in zip(ev,old)))
 t=[list(map(float,x.split()[2:])) for x in (d/'console.log').read_text().splitlines() if x.startswith('TIMER ')]
 secs=t[1][1]-t[0][1]
 pid=(d/'pid').read_text().strip()
 samples=[x for x in map(str.split,(d/'gpu.log').read_text().splitlines()) if len(x)>10 and x[2]==pid]
 start,end=[datetime.datetime.fromtimestamp(x[0]).strftime('%H:%M:%S') for x in t]
 sm=[int(x[4]) for x in samples if start<x[0]<=end and x[4]!='-']
 perf.append([mode,round(4100/secs,2),round(statistics.mean(sm),2),max(int(x[10]) for x in samples),len(sm)])
save('speed','输入 FPS 进程SM活跃率% 峰值显存MiB 采样次数',perf)
rows=[];frames=[];summary=[]
for n,(e,a) in enumerate(zip(*runs)):
 base=[e['wall_time_hkt'][11:],n,e['video_pts_s']]
 for p,q in zip(e['persons'],a['persons']):
  rows.append(base+[p['person_idx'],p['conf'],int(p['used_by_rule'])]+[r['models'][k]['helmet_conf'] for k in models for r in (p,q)]+p['bbox'])
 frames.append(base+[len(e['persons']),sum(p['used_by_rule'] for p in e['persons'])]+[max((b['conf'] for b in e['raw_boxes'][k] if b['class']=='helmet'),default=None) for k in models])
assert len(rows)==4616
h='画面时间 帧号 PTS秒 框号 person 过门槛 '+' '.join(k+'整帧 '+k+'人体框' for k in models)+' x1 y1 x2 y2'
for label,start,end in [('全片',0,4277),('重点',1535,3466)]:
 rs=[r for r in rows if start<=r[1]<end]
 save(label,h,rs)
 for j,k in enumerate(models):
  for m,mode in enumerate(modes):
   idx=6+j*2+m
   v=[r[idx] for r in rs if r[idx]!=None]
   raw=[f[5+j] for f in frames[start:end] if not f[3] and f[5+j]!=None]
   summary.append([label,k,mode,len(rs),len(v),sum(x>=.5 for x in v),sum(r[5] and (r[idx] or 0)>=.5 for r in rs),len({r[1] for r in rs if r[5] and (r[idx] or 0)>=.5}),sum(any(p['used_by_rule'] and p['models'][k]['violation_conf']!=None for p in e['persons']) for e in runs[m][start:end]),sum(x>=.5 for x in raw) if not m else None])
save('frames','时间 帧号 PTS秒 人框数 达标人框数 A整帧最高 B整帧最高 C整帧最高 D整帧最高',frames)
save('summary','区间 模型 输入 总人框 有helmet分数 helmet≥0.5 双达标框 双达标帧 违规命中帧 无人框但整帧≥0.5',summary)
print(*summary,*perf,sep='\n')
