import json,csv,glob
from pathlib import Path
from PIL import Image
o=Path('temp2/2721/linear_abcd_20261228_110320-110326')
events=json.loads((o/'linear_details.json').read_text())['events']
old=json.load(open(glob.glob('temp2/2721/*details.json')[0]))['events']
rows=list(csv.DictReader(open(o/'linear_person_boxes_abcd_conf.csv',encoding='utf-8-sig')))
assert len(events)==len(old)==75 and len(rows)==175
idx=0
for e,a in zip(events,old):
 assert e['video_pts_s']==a['video_pts_s']
 assert [(p['conf'],p['bbox']) for p in e['persons']]==[(p['conf'],p['bbox']) for p in a['persons']]
 with Image.open(o/e['image_file']) as im: im.verify()
 for p in e['persons']:
  row=rows[idx];idx+=1
  assert int(row['frame_number'])==e['frame_number'] and int(row['person_idx'])==p['person_idx']
  for k,m in p['models'].items():
   v=m['violation_conf']
   assert row[k.lower()+'_violation_conf']==('' if v is None else f'{v:.4f}')
assert idx==175
with open(o/'comparison.csv','w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f)
 w.writerow(['model','head_frames','violation_frames','max_head','head_1956','first_trigger_hkt'])
 for k in 'ABCD':
  scores=[];n=cnt=0;first=''
  for e in events:
   ms=[p['models'][k] for p in e['persons'] if p['used_by_rule']]
   score=max((m['head_conf'] or 0 for m in ms),default=0)
   scores.append(score)
   hit=any(m['violation_conf'] is not None for m in ms)
   n+=hit;cnt=max(0,cnt+(1 if hit else -1))
   if cnt>=8 and not first:first=e['wall_time_hkt']
   if e['frame_number']==1956:target=score or ''
  w.writerow([k,sum(s>0 for s in scores),n,max(scores),target,first])
