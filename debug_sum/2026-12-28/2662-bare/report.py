import sys,json,numpy as np
for k in 'ABCD':
 a=np.array(json.load(open(sys.argv[1]+'/'+k+'.json'))[0]['values']).reshape(8,8,300,6)
 r=[]
 for i,m in enumerate(['base','head','hands','grayvest','scene','zoom2','zoom4','hair']):
  x,y,z,w,c,l=a[:,i].transpose(2,0,1)
  t=[.5,.5,.5,.5,.5,1,2,.5][i]
  mask=(abs((x+z)/2-650)<20*t)&(abs((y+w)/2-(210+(770-[0,0,0,0,0,540,675,0][i])*t))<17*t)
  v=[(c*mask*(l==j)).max(axis=1) for j in [1,0]]
  print(k,m,*(round(x.mean(),3) for x in v),sum(v[0]>=.5),sum(v[1]>=.5))
