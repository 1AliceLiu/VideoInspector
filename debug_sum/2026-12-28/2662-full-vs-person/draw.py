from pathlib import Path
import cv2,json,glob,csv,numpy as np,sys
b=Path(__file__).parent
s=(b/'replay.py').read_text()
exec(s[s.index('MODEL_KEYS ='):s.index('class SegmentProbe')].replace('(w, band_h)','(1250, band_h)').replace("event['wall_time_hkt']","'OSD top right'"))
l=Path('logs/2026-12-28/2662-full-vs-person/full')
o=Path('temp2/2662/full_vs_person_20261228/annotated')
o.mkdir()
ev=json.load(open(l/'full_details.json'))['events']
v=cv2.VideoCapture(glob.glob('temp2/2662/*mp4')[0])
for n,e in enumerate(ev):
 ok,im=v.read()
 assert ok and e['frame_number']==n
 vis=annotate_frame(im,e,dict(person_conf=.6,attribute_threshold=.5))
 assert cv2.imwrite(str(o/('frame_%05d.jpg'%n)),vis,[1,90])
assert not v.read()[0]
print(n+1)
