"""Create editable CapCut PC drafts using the public capcut-mate REST API.
No rendering endpoints. All media transfers stay on loopback; saved assets persist.
"""
from pathlib import Path
import argparse,json,sys,threading,http.server,uuid,urllib.request,urllib.parse,shutil,mimetypes,subprocess
from collections import defaultdict
from PIL import Image,ImageFont
SKILL=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SKILL/'scripts'))
from film_picture import warp
def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def write(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf8')
ALLOWED={'create_draft','add_images','add_audios','add_captions','add_keyframes','save_draft'}
class Assets(http.server.BaseHTTPRequestHandler):
    files={}
    def do_HEAD(self):
        p=self.files.get(self.path.split('?',1)[0])
        if not p:self.send_error(404);return
        self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(p.name)[0] or 'application/octet-stream');self.send_header('Content-Length',str(p.stat().st_size));self.end_headers()
    def do_GET(self):
        p=self.files.get(self.path.split('?',1)[0])
        if not p:self.send_error(404);return
        self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(p.name)[0] or 'application/octet-stream');self.send_header('Content-Length',str(p.stat().st_size));self.end_headers()
        try:
            with p.open('rb') as f:shutil.copyfileobj(f,self.wfile)
        except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):pass
    def log_message(self,*args):pass
def main():
    cfg=read(SKILL/'windows-runtime.json').get('capcut_pc',{})
    p=argparse.ArgumentParser(description='Build editable CapCut PC timelines; never render video.')
    p.add_argument('episode',type=Path,help='Directory containing episode.json')
    p.add_argument('audio_package',type=Path)
    p.add_argument('--api',default=cfg.get('api','http://127.0.0.1:30018'))
    p.add_argument('--upstream-dir',type=Path,default=cfg.get('upstream_dir'))
    p.add_argument('--deployer',type=Path,default=cfg.get('deployer'))
    p.add_argument('--draft-root',type=Path,default=cfg.get('draft_root'))
    p.add_argument('--project-prefix',default=cfg.get('default_project_prefix','Film'))
    p.add_argument('--image-label',default='ZImage',help='Name the actual image pipeline in the project/track, e.g. FilterD')
    p.add_argument('--version',default='v1');p.add_argument('--deploy',action='store_true')
    p.add_argument('--check-only',action='store_true',help='Validate inputs locally; no API calls or project creation')
    a=p.parse_args()
    endpoint=urllib.parse.urlsplit(a.api)
    if endpoint.scheme!='http' or endpoint.hostname not in ('127.0.0.1','localhost','::1') or endpoint.username or endpoint.password:
        p.error('API must use a local loopback HTTP endpoint')
    for label,value in [('version',a.version),('project-prefix',a.project_prefix),('image-label',a.image_label)]:
        if not value or any(c in value for c in '/\\\\:*?\"<>|') or value in ('.','..'):p.error('Invalid '+label)
    if not a.upstream_dir or not a.upstream_dir.is_dir():p.error('Missing capcut-mate upstream directory')
    UP=a.upstream_dir.resolve()
    if a.deploy and (not a.deployer or not a.deployer.is_file() or not a.draft_root or not a.draft_root.is_dir()):p.error('Missing native deployer or CapCut draft root')
    for resource in ['assets/scrim.png','assets/fonts/NotoSerifCJKjp-Bold.otf']:
        if not (SKILL/resource).is_file():p.error('Missing skill resource: '+resource)
    base=a.episode.resolve();project=read(base/'episode.json');pkg=read(a.audio_package);timeline=read(pkg['timeline']);total=round(pkg['seconds']*1e6)
    if len(project['lines'])!=len(timeline) or any(any(str(x.get(k))!=str(y.get(k)) for k in ('id','ja','role')) for x,y in zip(project['lines'],timeline)):raise ValueError('Audio/text manifest mismatch')
    # Fail before creating API drafts or output directories if dependencies are incomplete.
    pre_shots=sorted(project['shots'],key=lambda s:s['at'])
    pre_starts=[warp(round(s['at']*25),timeline)*40000 for s in pre_shots]
    if not pre_starts or pre_starts[0]!=0 or any(x>=y for x,y in zip(pre_starts,pre_starts[1:]+[total])):raise ValueError('Invalid image coverage')
    for s in pre_shots:
        if not (base/s['image']).is_file():raise FileNotFoundError(base/s['image'])
        for crop in [s.get('crop',[0,0,1]),s.get('crop_end',s.get('crop',[0,0,1]))]:
            x,y,z=crop
            if z<=0 or min(x,y)<0 or max(x+z,y+z)>1.000001:raise ValueError('Crop exceeds image bounds')
    for q in pkg['dialogue']+pkg['music']:
        if not Path(q['file']).is_file():raise FileNotFoundError(q['file'])
        if q['start_us']<0 or q['duration_us']<=0 or q['start_us']+q['duration_us']>total+100:raise ValueError('Audio clip outside timeline')
    name=a.project_prefix+'_'+base.name+'_'+a.image_label+'_MusicVAE_'+a.version
    if a.check_only:
        print(json.dumps({'status':'input_preflight_passed','episode':str(base),'seconds':total/1e6,'shots':len(pre_shots),'voice_clips':len(pkg['dialogue']),'music_cues':len(pkg['music']),'api_called':False,'deployed':False}));return
    if a.deploy and (a.draft_root/name).exists():raise FileExistsError(a.draft_root/name)
    out=base/('capcut-pc-'+a.version);out.mkdir(exist_ok=False);events=[];tracks={};text_ids={}
    write(out/'episode-input.json',project)
    write(out/'audio-package-input.json',pkg)
    open_review=read(base/'open-review.json') if (base/'open-review.json').exists() else None
    if open_review:write(out/'source-open-review-input.json',open_review)
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Assets);threading.Thread(target=server.serve_forever,daemon=True).start()
    def url(file):
        file=Path(file).resolve()
        if not file.is_file():raise FileNotFoundError(file)
        key='/'+uuid.uuid4().hex+file.suffix;Assets.files[key]=file
        return f'http://127.0.0.1:{server.server_port}'+key
    def call(name,payload):
        if name not in ALLOWED:raise ValueError('Only timeline authoring is allowed')
        req=urllib.request.Request(a.api+'/openapi/capcut-mate/v1/'+name,data=json.dumps(payload,ensure_ascii=False).encode(),headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=300) as response:result=json.load(response)
        if result.get('code',0) not in (0,200):raise RuntimeError(str(result))
        data=result.get('data',result);events.append({'endpoint':name,'response':data});write(out/'api-calls.json',events)
        print(name,'OK',flush=True);return data
    def us(seconds):return warp(round(seconds*25),timeline)*40000
    try:
        draft=call('create_draft',{'width':1920,'height':1080})['draft_url']
        ident=urllib.parse.parse_qs(urllib.parse.urlsplit(draft).query)['draft_id'][0]
        shots=sorted(project['shots'],key=lambda s:s['at']);starts=[us(s['at']) for s in shots];ends=starts[1:]+[total]
        if starts[0]!=0 or any(x>=y for x,y in zip(starts,ends)):raise ValueError('Invalid image coverage')
        imgs=[]
        for s,start,end in zip(shots,starts,ends):
            file=base/s['image']
            with Image.open(file) as im:w,h=im.size
            imgs.append({'image_url':url(file),'width':w,'height':h,'start':start,'end':end})
        result=call('add_images',{'draft_url':draft,'image_infos':json.dumps(imgs)})
        tracks[result['track_id']]='01 · '+a.image_label+' scenes';scene_ids=result['segment_ids'];keys=[]
        for s,sid,start,end in zip(shots,scene_ids,starts,ends):
            for offset,crop in [(0,s.get('crop',[0,0,1])),(end-start,s.get('crop_end',s.get('crop',[0,0,1])))]:
                x,y,z=crop
                if z<=0 or min(x,y)<0 or max(x+z,y+z)>1.000001:raise ValueError('Crop exceeds image bounds')
                # Clip position is measured in half-canvas units. Positive Y points up.
                tx=(1-2*x-z)/z;ty=(2*y+z-1)/z
                for prop,value in [('UNIFORM_SCALE',1/z),('KFTypePositionX',tx*1920),('KFTypePositionY',ty*1080)]:
                    keys.append({'segment_id':sid,'property':prop,'offset':offset,'value':value})
        kr=call('add_keyframes',{'draft_url':draft,'keyframes':json.dumps(keys)})
        if kr['keyframes_added']!=len(keys):raise ValueError('Some keyframes were rejected')
        # One editable voice track per role; every spoken line remains separate.
        by_role=defaultdict(list)
        for q in pkg['dialogue']:by_role[q['role']].append(q)
        for role,rows in by_role.items():
            infos=[{'audio_url':url(q['file']),'start':q['start_us'],'end':q['start_us']+q['duration_us'],'duration':q['duration_us'],'volume':1.0} for q in rows]
            r=call('add_audios',{'draft_url':draft,'audio_infos':json.dumps(infos)});tracks[r['track_id']]='VOICE · '+role
        for q in pkg['music']:
            infos=[{'audio_url':url(q['file']),'start':q['start_us'],'end':q['start_us']+q['duration_us'],'duration':q['duration_us'],'volume':1.0}]
            r=call('add_audios',{'draft_url':draft,'audio_infos':json.dumps(infos)});tracks[r['track_id']]='MUSIC · '+q['id']
        scrim=SKILL/'assets/scrim.png'
        with Image.open(scrim) as im:w,h=im.size
        r=call('add_images',{'draft_url':draft,'image_infos':json.dumps([{'image_url':url(scrim),'width':w,'height':h,'start':0,'end':total}])});tracks[r['track_id']]='02 · Subtitle shade'
        def captions(rows,name,size,y):
            payload={'draft_url':draft,'captions':json.dumps(rows,ensure_ascii=False),'font_size':size,'text_color':'#FFFFFF','border_color':'#141A22','border_width':6,'alignment':1,'line_max_width':.90,'transform_y':y*1080,'has_shadow':True,'shadow_info':{'shadow_alpha':.7,'shadow_color':'#000000','shadow_diffuse':7,'shadow_distance':2,'shadow_angle':-45}}
            r=call('add_captions',payload);tracks[r['track_id']]=name
            for tid in r['text_ids']:text_ids[tid]=name
        for lang,size,y in [('ja',18,-.70)]:
            rows=[{'start':q['a']*40000,'end':q['b']*40000,'text':q[lang],'font_size':size} for q in timeline]
            captions(rows,'SUB · '+lang.upper(),size,y)
        for lang,size,y in [('ja',16,.77)]:
            rows=[{'start':us(q['from']),'end':min(total,us(q['to'])),'text':q[lang],'font_size':size} for q in project.get('labels',[])]
            if rows:captions(rows,'TITLE · '+lang.upper(),size,y)
        if project.get('fiction'):
            captions([{'start':0,'end':total,'text':'本作はフィクションです。','font_size':7}],'Fiction notice',7,-.94)
        call('save_draft',{'draft_url':draft})
        saved=UP/'output/draft'/ident
        content=read(saved/'draft_content.json');meta=read(saved/'draft_meta_info.json')
        # Preserve dependencies outside API cache/cleanup and remove loopback URLs.
        if (saved/'assets').exists():shutil.copytree(saved/'assets',out/'assets')
        old=str(saved).replace('\\','/');new=str(out).replace('\\','/')
        def replace(v):
            if isinstance(v,str):return v.replace('\\','/').replace(old,new) if old in v.replace('\\','/') else v
            if isinstance(v,list):return [replace(x) for x in v]
            if isinstance(v,dict):return {k:replace(x) for k,x in v.items()}
            return v
        content=replace(content);meta=replace(meta);content['fps']=25;content['duration']=total
        # Native editable mirroring; crop coordinates describe the mirrored image.
        scene_flips={sid:bool(s.get('flip_x',False)) for sid,s in zip(scene_ids,shots)}
        for tr in content['tracks']:
            for seg in tr['segments']:
                if seg['id'] in scene_flips:
                    seg['clip']['flip']['horizontal']=scene_flips[seg['id']]
        font_dir=out/'assets/fonts';font_dir.mkdir(parents=True,exist_ok=True)
        source_font=SKILL/'assets/fonts/NotoSerifCJKjp-Bold.otf';font=font_dir/source_font.name;shutil.copy2(source_font,font)
        for tr in content['tracks']:tr['name']=tracks.get(tr['id'],tr.get('name','Main'))
        for mat in content['materials'].get('texts',[]):
            mat['font_path']=font.as_posix();mat['font_name']='Noto Serif CJK JP';mat['font_id']='';mat['fonts']=[]
            body=json.loads(mat['content'])
            for style in body.get('styles',[]):style['font']={'id':'','path':font.as_posix()}
            mat['content']=json.dumps(body,ensure_ascii=False)
        for mat in content['materials'].get('videos',[])+content['materials'].get('audios',[]):
            path=mat.get('path','')
            if not path or path.startswith(('http://','https://')) or not Path(path).is_file():raise ValueError('Draft has missing/nonlocal media: '+path)
        allseg=[s for tr in content['tracks'] for s in tr['segments']]
        for s in allseg:
            t=s['target_timerange']
            if t['start']<0 or t['duration']<=0 or t['start']+t['duration']>total+100:raise ValueError('Segment beyond timeline')
        write(out/'draft_content.json',content);write(out/'draft_meta_info.json',meta)
        report={'status':'structure_validated_ui_review_pending','mode':'timeline only; no video rendering','api_source':'https://github.com/Hommy-master/capcut-mate','draft_id':ident,'seconds':total/1e6,'shots':len(shots),'voice_clips':len(pkg['dialogue']),'music_cues':len(pkg['music']),'subtitle_cues':len(timeline),'tracks':tracks,'media_paths_verified':True,'subtitle_font':'Local Noto Serif CJK JP Bold; native appearance pending UI review'}
        if a.deploy:
            root=a.draft_root
            exe=a.deployer
            subprocess.run([str(exe),'--root',str(root),'--name',name,'--input',str(out)],check=True)
            report['pc_project']=str(root/name)
        if open_review:report['open_source_review']=open_review
        write(out/'timeline-qa.json',report);print(json.dumps(report,ensure_ascii=False),flush=True)
    finally:server.shutdown();server.server_close()
if __name__=='__main__':main()
