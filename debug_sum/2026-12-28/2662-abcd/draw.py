from pathlib import Path
import cv2,json,glob,csv,numpy as np,sys
b=Path(__file__).parent
s=(b/'test.py').read_text()
exec(s[s.index('MODEL_KEYS ='):s.index('class SegmentProbe')].replace('(w, band_h)','(1250, band_h)').replace("event['wall_time_hkt']","'OSD top right'"))
l=Path('logs/2026-12-28/2662-abcd')
o=Path('temp2/2662/helmet_abcd_20261228/annotated')
o.mkdir()
ev=json.load(open(l/'abcd_details.json'))['events']
v=cv2.VideoCapture(glob.glob('temp2/2662/*mp4')[0])
idx=[0]+[int(i) for i,t,d in csv.reader(open(l/'clock.csv')) if float(d)>20]
parts=[]
for n,e in enumerate(ev):
 ok,im=v.read()
 assert ok and e['frame_number']==n
 if n in idx:
  p=cv2.resize(im[49:100,1705:1853],(82,29))
  parts.append(p)
  if len(parts)%10==0:cv2.imwrite(str(l/'times.jpg'),np.vstack([np.hstack(parts[j:j+10]) for j in range(0,len(parts),10)]))
 vis=annotate_frame(im,e,dict(person_conf=.6,attribute_threshold=.5))
 assert cv2.imwrite(str(o/('frame_%05d.jpg'%n)),vis,[1,90])
assert not v.read()[0]
cv2.imwrite(str(l/'times.jpg'),np.vstack([np.hstack((parts+[p]*5)[j:j+10]) for j in range(0,180,10)]))
print(n+1)
