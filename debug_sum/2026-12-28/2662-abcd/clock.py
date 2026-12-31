import cv2,glob,numpy as np,csv
v=cv2.VideoCapture(glob.glob('temp2/2662/*mp4')[0])
prev=None;rows=[]
while True:
 ok,im=v.read()
 if not ok:break
 r=im[50:99,1818:1851,1]
 delta=cv2.absdiff(prev,r).mean() if prev is not None else 0
 rows.append((len(rows),round(v.get(0)),round(delta,2)))
 prev=r.copy()
with open('logs/2026-12-28/2662-abcd/clock.csv','w') as f:csv.writer(f).writerows(rows)
print(len(rows),sorted([x[2] for x in rows],reverse=True)[165:180])
print([x for x in rows if x[2]>10 and (1500<x[0]<1600 or 3400<x[0]<3500)])
