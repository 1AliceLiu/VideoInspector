import sys,json,cv2,glob,numpy as np
v=cv2.VideoCapture(glob.glob('temp2/2662/*mp4')[0])
ev=json.load(open('temp2/2662/full_vs_person_20261228/events.json'))
with open(sys.argv[1]+'/images.bin','xb') as fp:
 for n in [1800,2000,2100,2200,2400,2600,2800,3000]:
  while v.get(1)<n: assert v.grab()
  ok,a=v.read()
  assert abs(v.get(0)-1000*ev[n]['video_pts_s'])<1
  for mode in ('base','head','hands','grayvest','scene','zoom2','zoom4','hair'):
   im=a.copy()
   if mode=='head':im[750:779,1280:1324]=a[750:779,1210:1254]
   if mode=='hair':im[752:770,1280:1324]=a[752:770,1210:1254]
   if mode=='hands':im[789:820,1260:1304]=a[789:820,1200:1244]
   if mode=='grayvest':im[779:840,1260:1340]=cv2.cvtColor(im[779:840,1260:1340],cv2.COLOR_BGR2GRAY)[:,:,None]
   if mode=='scene':
    im[:]=64;im[718:930,1220:1380]=a[718:930,1220:1380]
   if mode=='zoom2':im=im[540:1080,650:1610]
   if mode=='zoom4':im=im[675:945,975:1455]
   z=np.zeros((960,960,3),np.uint8)
   z[210:750]=cv2.resize(im,(960,540),interpolation=cv2.INTER_LINEAR)
   (z[:,:,::-1].transpose(2,0,1).astype('float32')/255).tofile(fp)
