import json,statistics
es=json.load(open('temp2/2662/full_vs_person_20261228/events.json'))[1535:3466]
assert len(es)==1931 and es[0]['wall_time_hkt'].endswith('15:36:44') and es[-1]['wall_time_hkt'].endswith('15:38:00')
for k in 'ABCD':
 def boxes(e,label):
  return [b for b in e['raw_boxes'][k] if b['class']==label and 1250<(b['bbox'][0]+b['bbox'][2])/2<1335 and 730<(b['bbox'][1]+b['bbox'][3])/2<790]
 m=[];h=[];v=[];sizes=[];bg=[]
 for e in es:
  m.append(max([b['conf'] for b in boxes(e,'helmet')]+[0]))
  h.append(max([b['conf'] for b in boxes(e,'head')]+[0]))
  v.append(any(p['used_by_rule'] and p['models'][k]['violation_conf'] for p in e['persons']))
  bg.append(any(b['class']=='head' and b['conf']>=.5 and b['bbox'][0]>1750 for b in e['raw_boxes'][k]))
  for b in boxes(e,'helmet'):
   if b['conf']>=.5:
    x,y,r,t=b['bbox'];sizes.append((r-x,t-y))
 print(k,'helmet,head,both,violation,other_right_head',sum(x>=.5 for x in m),sum(x>=.5 for x in h),sum(x>=.5 and y>=.5 for x,y in zip(m,h)),sum(v),sum(bg),'size',list(map(statistics.median,zip(*sizes))))
 print('Ablation frames DS',[m[n-1535] for n in [1800,2000,2100,2200,2400,2600,2800,3000]])
