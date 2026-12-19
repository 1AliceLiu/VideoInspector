import sys, time, json
from pathlib import Path
sys.path.insert(0, '/app')
import yaml
from pyservicemaker import Pipeline, Probe, BatchMetadataOperator
from server.pipeline.builder import PipelineBuilder
from server.pipeline.probe import SafetyProbe
class Check(BatchMetadataOperator):
    def handle_metadata(self, batch):
        for f in batch.frame_items:
            people,parts=[],[]
            for o in f.object_items:
                b=o.rect_params
                rect=(b.left,b.top,b.left+b.width,b.top+b.height)
                if o.unique_component_id==1:
                    people.append((rect,o.confidence))
                if o.unique_component_id==3:
                    parts.append((o.label,o.confidence,b.left+b.width/2,b.top+b.height/2,rect))
            from types import SimpleNamespace as NS
            hits=0
            for (x,y,r,b),score in people:
                person=NS(rect_params=NS(left=x,top=y,width=r-x,height=b-y))
                if score>=0.6 and SafetyProbe._match_violation(person,parts,'head',0.5) is not None:
                    hits+=1
            print('ROW',f.source_id,f.frame_number,len(people),len(parts),hits,flush=True)
cfg=yaml.safe_load(Path('/replay/config.replay.yaml').read_text())
cfg['cameras']*=2
builder=PipelineBuilder(cfg,Path('/app/deploy'))
p=Pipeline('gate-test')
p.add('nvstreammux','mux',{'batch-size':2,'width':1920,'height':1080,'batched-push-timeout':100000,'live-source':0})
for i in range(2):
    name='src'+str(i)
    if i==0 and sys.argv[1]!='empty':
        p.add('nvurisrcbin',name,{'uri':'file:///replay/cam2676.mp4','drop-frame-interval':2})
        p.add('identity','limit',{'eos-after':351})
        p.link(name,'limit')
        name='limit'
    else:
        p.add('videotestsrc',name,{'num-buffers':350,'pattern':2})
        p.add('nvvideoconvert','conv'+name)
        p.add('capsfilter','caps'+name,{'caps':'video/x-raw(memory:NVMM),format=NV12,width=1920,height=1080'})
        p.link(name,'conv'+name,'caps'+name)
        name='caps'+name
    p.link((name,'mux'),('','sink_%u'))
last=builder._add_inference_chain(p)
p.attach(last,Probe('check',Check()))
for i in range(2):
    p.add('fakesink','sink'+str(i),{'sync':False,'async':False})
    p.link(('demux','sink'+str(i)),('src_%u',''))
p.start().wait()
print('DONE',flush=True)
