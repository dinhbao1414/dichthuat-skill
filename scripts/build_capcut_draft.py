"""Build an editable CapCut STDraft using the installed plugin's atomic helpers.
Two stages: prepare config.json output_dir; build bundle.json upload-map.json.
This script does not upload, contact CapCut, or render a flattened video.
"""
import argparse, hashlib, json, sys, wave
from pathlib import Path
from PIL import Image, ImageFont
sys.path.insert(0,str(Path(__file__).resolve().parent))
from film_picture import warp

def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def write(p,x):Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf8')
def prepare(config,output):
 c=read(config);project=read(c['manifest']);timeline=read(c['timeline']);score=read(c['arrangement'])
 if len(project['lines'])!=len(timeline) or any(any(str(row.get(k))!=str(q.get(k)) for k in ('id','ja','role')) for row,q in zip(project['lines'],timeline)):
  raise ValueError('Manifest dialogue differs from prepared voice/subtitle timeline; prepare audio again')
 base=Path(c['manifest']).resolve().parent;out=Path(output).resolve();out.mkdir(parents=True,exist_ok=False)
 with wave.open(c['dialogue'],'rb') as f:seconds=f.getnframes()/f.getframerate()
 total=round(seconds*1000);assets=[];seen={};shots=[]
 def asset(file,kind):
  p=Path(file).resolve()
  if p in seen:return seen[p]
  if not p.is_file():raise ValueError('Missing asset '+str(p))
  ident=kind+'-'+str(len(assets)+1).zfill(3);seen[p]=ident
  assets.append({'client_id':ident,'file':str(p),'file_name':p.name,'size_bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'kind':kind})
  return ident
 starts=[warp(round(s['at']*25),timeline)*40 for s in project['shots']]
 ends=starts[1:]+[total]
 if not starts or starts[0]!=0 or any(a>=b for a,b in zip(starts,ends)):raise ValueError('Invalid shot timeline')
 for s,start,end in zip(project['shots'],starts,ends):
  path=(base/s['image']).resolve()
  with Image.open(path) as im:
   if abs(im.width/im.height-16/9)>.015:raise ValueError('Prepare image in 16:9 before CapCut import')
  x,y,z=s.get('crop',[0,0,1])
  if not (0<z<=1 and 0<=x<=1-z+1e-7 and 0<=y<=1-z+1e-7):raise ValueError('Invalid crop')
  shots.append({'asset':asset(path,'image'),'start_ms':start,'duration_ms':end-start,'crop':[x,y,x+z,y+z],'purpose':s.get('purpose','')})
 dialogue=asset(c['dialogue'],'dialogue')
 music=[]
 if score.get('overlapping_cues_use_full_stem'):
  music=[{'asset':asset(Path(c['arrangement']).parent/'Music.wav','music'),'start_ms':0,'duration_ms':total,'purpose':'Summed music stem: overlapping scene cues retained in source arrangement.'}]
 else:
  for cue in score['cues']:
   with wave.open(cue['capcut_file'],'rb') as f:duration=round(1000*f.getnframes()/f.getframerate())
   expected=round((cue['end']-cue['start'])*1000)
   if abs(duration-expected)>1:raise ValueError('Music source range mismatch')
   music.append({'asset':asset(cue['capcut_file'],'music'),'start_ms':round(cue['start']*1000),'duration_ms':expected,'purpose':cue['purpose']})
 scrim=asset(c['scrim'],'scrim') if c.get('scrim') else None
 bundle={'version':1,'seconds':seconds,'duration_ms':total,'fps':25,'width':1920,'height':1080,'config':c,'assets':assets,'shots':shots,'dialogue':dialogue,'music':music,'scrim':scrim,'timeline':timeline,'labels':project.get('labels',[]),'fiction':project.get('fiction',False)}
 write(out/'bundle.json',bundle);write(out/'upload-files.json',[{'client_id':x['client_id'],'file':x['file']} for x in assets]);write(out/'upload-metadata.json',[{'file_name':x['file_name'],'size_bytes':x['size_bytes']} for x in assets])
 print(json.dumps({'bundle':str(out/'bundle.json'),'assets':len(assets),'shots':len(shots),'subtitle_cues':len(timeline),'seconds':seconds}))

def build(bundle_path,map_path):
 b=read(bundle_path);out=Path(bundle_path).parent;c=b['config'];uploads=read(map_path)
 sys.path.insert(0,str(Path(c['builder_skill'])/'scripts'))
 from apply_materials import apply_video,apply_audio,apply_text
 from manage_materials import update_material
 bindings={x['client_id']:x for x in uploads}
 if len(bindings)!=len(uploads) or set(bindings)!=set(x['client_id'] for x in b['assets']):raise ValueError('Upload mapping incomplete or contains duplicates')
 for item in b['assets']:
  if hashlib.sha256(Path(item['file']).read_bytes()).hexdigest()!=item['sha256']:raise ValueError('Local asset changed after upload preparation: '+item['client_id'])
 def uri(ident):
  u=bindings[ident]
  if not u.get('success') or not u.get('uri','').startswith(('vid://','tos://','asset://')):raise ValueError('Asset not finalized: '+ident)
  return u['uri']
 # Only the empty initial DRAFT root is handwritten, per STDraft protocol.
 draft={'version':'0.1.0','segments':[{'id':'draft','type':'DRAFT','attributes':{'width':1920,'height':1080,'ratio_type':'custom'}}]}
 warnings=[];records=[]
 def apply(fn,tag,**args):
  nonlocal draft
  result=fn(draft,**args)
  if not result['check_result']['valid']:raise ValueError(result['check_result'])
  draft=result['draft'];warnings.extend(result.get('warnings',[]));ids=result.get('added_segment_ids',[])
  if ids:records.append({'tag':tag,'segments':ids})
  return ids
 for i,s in enumerate(b['shots']):
  ids=apply(apply_video,f'shot-{i+1}',source=uri(s['asset']),start_ms=s['start_ms'],duration_ms=s['duration_ms'],meta_type='photo',volume=0,layer=0)
  if s['crop']!=[0,0,1,1]:apply(update_material,'crop',segment_id=ids[0],crop=s['crop'])
 if b['scrim']:apply(apply_video,'caption-scrim',source=uri(b['scrim']),start_ms=0,duration_ms=b['duration_ms'],meta_type='photo',volume=0,layer=1)
 apply(apply_audio,'dialogue',source=uri(b['dialogue']),meta_type='SOUND',start_ms=0,duration_ms=b['duration_ms'],volume=1,layer=0)
 for i,m in enumerate(b['music']):apply(apply_audio,f'music-{i+1}',source=uri(m['asset']),meta_type='MUSIC',start_ms=m['start_ms'],duration_ms=m['duration_ms'],volume=1,layer=1)
 font=c.get('font','vimo://7317175475195875841')
 def text(content,start,end,size,y,layer,tag):
  selected_font=c.get('font_vi',font) if tag.endswith('-vi') else font
  apply(apply_text,tag,content=content,start_ms=start,duration_ms=end-start,layout={'position_x':0,'position_y':y,'layer':layer},text_style={'font':selected_font,'font_size':size,'alignment':1,'text_color':'#FFFFFFFF','border_color':'#000000FF','border_width':.1,'border_alpha':1})
 local_font=Path(__file__).resolve().parents[1]/'assets/fonts/NotoSerifCJKjp-Bold.otf'
 for q in b['timeline']:
  for lang,y,px,layer in [('ja',-.69,76,2)]:
   s=px
   while ImageFont.truetype(str(local_font),s).getlength(q[lang])>1730 and s>25:s-=1
   text(q[lang],q['a']*40,q['b']*40,s/10.6667,y,layer,'subtitle-'+str(q['id'])+'-'+lang)
 for label in b['labels']:
  start,end=[warp(round(label[k]*25),b['timeline'])*40 for k in ('from','to')]
  text(label['ja'],start,end,4.3,.84,4,'label-ja')
 if b['fiction']:
  text('本作はフィクションです。',0,b['duration_ms'],1.9,-.90,6,'fiction-ja')
 # Independent checks of delivered content/timing, beyond the builder structure.
 segments=draft['segments'];types={k:sum(s['type']==k for s in segments) for k in ('VIDEO','AUDIO','TEXT')}
 if types['TEXT']!=len(b['timeline'])+len(b['labels'])+(1 if b['fiction'] else 0):raise ValueError('Missing editable text')
 for s in segments:
  if s['type']=='DRAFT':continue
  t=s['timeline'];assert 0<=t['start.ms']<t['start.ms']+t['duration.ms']<=b['duration_ms']
 report={'validated_local_structure':True,'counts':types,'duration_ms':b['duration_ms'],'editable_cues':len(b['timeline']),'source_audio_ranges_checked':True,'warnings':sorted(set(warnings)),'visual_preview':'pending CapCut browser','export':'not performed','records':records}
 write(out/'draft-prepush.json',draft);write(out/'draft-local-QA.json',report)
 print(json.dumps({k:v for k,v in report.items() if k not in ('records','warnings')}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','build']);p.add_argument('first');p.add_argument('second');a=p.parse_args()
 (prepare if a.action=='prepare' else build)(a.first,a.second)
