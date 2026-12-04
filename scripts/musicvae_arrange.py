"""Arrange actual MusicVAE motifs into sample-based, scene-length stereo cues.
Requires numpy; FFmpeg is used only to decode audio samples. Output is WAV/MIDI,
never video. Narrative spotting is authored from verified events. Cue times
default to source seconds; the illustrated workflow can supply edited seconds.
"""
import argparse, hashlib, json, math, struct, subprocess, wave
from pathlib import Path
import numpy as np

RATE=24000
PROFILES={
 'anticipation':(74,'minor',.38,['piano','cello']),
 'longing':(66,'minor',.43,['piano','cello','violin']),
 'memory':(64,'minor',.35,['piano','violin']),
 'fragile':(68,'minor',.28,['piano','cello']),
 'resolution':(72,'major',.52,['piano','cello','violin']),
 'comedy':(100,'major',.45,['piano','pizz']),
 'magic':(82,'major',.36,['piano','glock','violin']),
 'mystery':(72,'minor',.35,['piano','cello']),
 'threat':(94,'minor',.52,['piano','cello','violin']),
 'plan':(92,'minor',.40,['piano','pizz']),
 'suspicion':(82,'minor',.32,['piano','pizz']),
 'discovery':(80,'major',.44,['piano','glock','violin']),
 'outro':(76,'major',.40,['piano','cello']),
 'sting':(92,'minor',.45,['piano','pizz'])}

def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def write(p,x):Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf8')
def warp(seconds,cues):
 f=round(seconds*25);delta=0
 for c in cues:
  if f<c['oa']:break
  if f<c['ob']:return (c['a']+round((f-c['oa'])*(c['b']-c['a'])/(c['ob']-c['oa'])))/25
  delta=c['b']-c['ob']
 return (f+delta)/25
def wav(path,data):
 if not np.isfinite(data).all() or np.max(np.abs(data),initial=0)>=1:raise ValueError('Nonfinite/clipped WAV')
 with wave.open(str(path),'wb') as w:
  w.setparams((1 if data.ndim==1 else data.shape[1],2,RATE,0,'NONE','not compressed'))
  w.writeframes(np.round(data*32767).astype('<i2').tobytes())
def decode(ff,p):
 return np.frombuffer(subprocess.check_output([ff,'-nostdin','-v','error','-i',str(p),'-ac','1','-ar',str(RATE),'-f','f32le','pipe:1']),dtype='<f4').copy()
def rms(x):return float(np.sqrt(np.mean(x*x))) if len(x) else 0.
def db(x):return 20*math.log10(max(1e-10,float(x)))

class Sampler:
 def __init__(self,ff,piano,strings):
  self.bank={};self.sources=[]
  files=[('piano',45+4*i,Path(piano)/f'Player_dyn1_rr1_{12+2*i:03}.wav') for i in range(8)]
  # VSCO filenames use C3=middle C. Measured fundamentals also checked.
  files += [(k,p,Path(strings)/f) for k,p,f in [('cello',57,'cello-A2.wav'),('violin',69,'violin-A3.wav'),('pizz',60,'pizz-C3.wav'),('glock',84,'glock-C5.wav')]]
  for k,p,f in files:
   x=decode(ff,f);x-=np.mean(x);peak=np.max(np.abs(x));x=x/max(peak,1e-8)
   self.bank.setdefault(k,[]).append((p,x))
   self.sources.append({'instrument':k,'midi':p,'file':str(f),'sha256':hashlib.sha256(f.read_bytes()).hexdigest()})
 def note(self,kind,pitch,duration):
  root,source=min(self.bank[kind],key=lambda item:abs(item[0]-pitch))
  ratio=2**((pitch-root)/12);n=round((duration+.65)*RATE)
  idx=np.arange(n)*ratio
  data=np.interp(idx,np.arange(len(source)),source,left=0,right=0).astype(np.float32)
  attack=.13 if kind in ('cello','violin') else .007
  envelope=np.minimum(1,np.arange(n)/(RATE*attack))
  release=np.maximum(0,1-(np.arange(n)/RATE-duration)/.65)
  data*=envelope*np.minimum(1,release)
  return data

def rank_sequences(bank):
 ranks=[]
 for i,s in enumerate(bank['sequences']):
  notes=s['notes'];p=[n['pitch'] for n in notes]
  # Prefer singable, sparse candidates; reject enormous register jumps.
  leaps=np.abs(np.diff(p));score=abs(len(p)-7)*2+sum(max(0,l-7) for l in leaps)+max(0,max(p)-min(p)-19)
  ranks.append((float(score),i))
 return sorted(ranks)
def snap(p,scale,center=67):
 while p<center-12:p+=12
 while p>center+12:p-=12
 return min([q for q in range(center-14,center+15) if q%12 in scale],key=lambda q:abs(q-p))
def arrange(cue,sequence,duration):
 bpm,mode,intensity,instruments=PROFILES[cue['mood']]
 bpm=cue.get('bpm',bpm);intensity=cue.get('intensity',intensity)
 # D minor / D major keeps related cues compatible and avoids abrupt key jumps.
 scale=[2,4,5,7,9,10,0] if mode=='minor' else [2,4,6,7,9,11,1]
 minor=mode=='minor';beat=60/bpm;bar=4*beat;events=[]
 def add(k,p,t,d,v,pan=0,origin='arranger'):
  if t<duration-.08 and d>.03:events.append({'instrument':k,'pitch':int(p),'start':round(max(0,t),4),'duration':round(min(d,duration-max(0,t)),4),'velocity':round(v,4),'pan':pan,'origin':origin})
 bars=max(1,math.ceil(duration/bar));roots=[50,46 if minor else 47,53 if minor else 54,48 if minor else 49]
 for b in range(bars):
  t=b*bar;degree=(b//2)%4;root=roots[degree];third=([3,4,4,4] if minor else [4,3,3,3])[degree]
  chord=[root,root+7,root+12+third];shape=.65+.35*math.sin(math.pi*(b+.5)/bars)
  # Separate voices: bass, broken inner harmony, bowed long tones; not a looped wav.
  add('piano',root-12,t,bar*.82,intensity*.29,-.12)
  for j,p in enumerate(chord[1:]+[root+12,root+7]):
   add('piano',p,t+(j+.5)*beat,beat*1.2,intensity*.19*shape,-.25)
  if 'cello' in instruments:
   add('cello',root,t,bar*.92,intensity*.12*shape,-.36)
  if 'violin' in instruments and b>=1:
   add('violin',snap(root+19,scale,72),t,bar*.88,intensity*.085*shape,.42)
  if 'pizz' in instruments:
   for j in (0,2):add('pizz',root+12,t+j*beat,beat*.45,intensity*.32,.28)
 # Develop two-bar motif with rests, register variation and phrase answer.
 phrase=8*beat
 for repeat,t in enumerate(np.arange(0,duration,phrase)):
  stretch=1 if repeat%3!=2 else 1.12
  for n in sequence['notes']:
   at=float(n['quantizedStartStep'])/4*beat*stretch
   length=(float(n['quantizedEndStep'])-float(n['quantizedStartStep']))/4*beat
   if at>=phrase-.1:continue
   pitch=snap(n['pitch'],scale,67)
   if repeat%2: pitch=snap(pitch+(2 if minor else 4),scale,67)
   # Leave room at the end of each phrase and give final cadence room to speak.
   when=float(t)+at
   if when>duration-max(.8,beat):continue
   add('piano',pitch,when,min(length*.88,phrase-at-.05),intensity*.62,-.05,'MusicVAE')
   if 'glock' in instruments and repeat%2==0 and int(n['quantizedStartStep'])%8==0:
    add('glock',pitch+12,when,min(length,1.5),intensity*.17,.38,'MusicVAE doubled')
 if duration>3:
  # A soft open fifth, not a grand resolution before the story earns it.
  for p in (50,57,65 if minor else 66):add('piano',p,max(0,duration-1.5),1.0,intensity*.17,0)
 return events,{'bpm':bpm,'mode':'D '+mode,'form':'intro, motif, harmonic development, answering phrase, soft cadence','instruments':instruments}

def midi(path,events):
 def vlq(v):
  a=[v&127];v>>=7
  while v:a.insert(0,(v&127)|128);v>>=7
  return bytes(a)
 instruments={'piano':(0,0),'cello':(1,42),'violin':(2,48),'pizz':(3,45),'glock':(4,9)}
 changes=[(0,b'\xff\x51\x03\x07\xa1\x20')]
 for k,(ch,program) in instruments.items():changes.append((0,bytes([0xc0+ch,program])))
 for e in events:
  ch=instruments[e['instrument']][0];t=round(e['start']*960);end=round((e['start']+e['duration'])*960)
  changes.extend([(t,bytes([0x90+ch,e['pitch'],max(1,min(127,round(e['velocity']*127)))])),(end,bytes([0x80+ch,e['pitch'],0]))])
 track=bytearray();prev=0
 for t,msg in sorted(changes,key=lambda x:x[0]):track+=vlq(t-prev)+msg;prev=t
 track+=b'\0\xff\x2f\0'
 Path(path).write_bytes(b'MThd'+struct.pack('>IHHH',6,0,1,480)+b'MTrk'+struct.pack('>I',len(track))+track)

def main():
 p=argparse.ArgumentParser();p.add_argument('plan',type=Path);p.add_argument('output',type=Path)
 a=p.parse_args();plan=read(a.plan);timeline=read(plan['timeline']);bank=read(plan['motifs']);out=a.output
 timebase=plan.get('timebase','source')
 if timebase not in ('source','edited'):raise ValueError('Invalid music timebase')
 def edit_time(seconds):return float(seconds) if timebase=='edited' else warp(seconds,timeline)
 if bank.get('engine')!='MusicVAE' or not bank.get('checkpoint_sha256'):raise ValueError('Real inference provenance required')
 if len({c['id'] for c in plan['cues']})!=len(plan['cues']):raise ValueError('Duplicate cue IDs')
 if any(c['mood'] not in PROFILES or not c.get('purpose') or c['from']>=c['to'] for c in plan['cues']):raise ValueError('Invalid narrative cue')
 out.mkdir(parents=True,exist_ok=False)
 sampler=Sampler(plan['ffmpeg'],plan['piano'],plan['samples']);voice=decode(plan['ffmpeg'],plan['dialogue']);total=len(voice)
 score=np.zeros((total,2),dtype=np.float32);rank=rank_sequences(bank);report=[]
 voice_envelope=np.zeros(total,dtype=np.float32)
 # Duck whole spoken turns, with lookahead and slow release; do not pump by syllable.
 for c in timeline:
  if not c.get('samples'):continue
  lo=max(0,round((c['a']/25-.12)*RATE));start=c['a']*960;end=min(total,start+c['samples']);tail=min(total,end+round(.7*RATE))
  voice_envelope[lo:start]=np.maximum(voice_envelope[lo:start],np.linspace(0,1,start-lo))
  voice_envelope[start:end]=1
  voice_envelope[end:tail]=np.maximum(voice_envelope[end:tail],np.linspace(1,0,tail-end))
 silence=np.ones(total,dtype=np.float32)
 for s in plan.get('silence',[]):
  lo,hi=[round(edit_time(s[k])*RATE) for k in ('from','to')]
  if not 0<=lo<hi<=total:raise ValueError(f'Silence outside dialogue duration: {s}')
  silence[lo:hi]=0
  fade=min(round(.35*RATE),lo,total-hi)
  if fade>0:
   silence[lo-fade:lo]=np.minimum(silence[lo-fade:lo],np.linspace(1,0,fade))
   silence[hi:hi+fade]=np.minimum(silence[hi:hi+fade],np.linspace(0,1,fade))
 for cue in plan['cues']:
  start,end=[edit_time(cue[k]) for k in ('from','to')];lo,hi=round(start*RATE),round(end*RATE)
  if not 0<=lo<hi<=total:raise ValueError(f'Cue outside dialogue duration: {cue}')
  index=cue.get('motif_index',rank[0][1]);events,form=arrange(cue,bank['sequences'][index],end-start)
  if not any(e['origin']=='MusicVAE' for e in events):raise ValueError('Cue has no model motif notes')
  data=np.zeros((hi-lo,2),np.float32)
  for e in events:
   x=sampler.note(e['instrument'],e['pitch'],e['duration'])*e['velocity'];at=round(e['start']*RATE);n=min(len(x),len(data)-at)
   pan=e['pan'];data[at:at+n,0]+=x[:n]*math.sqrt((1-pan)/2);data[at:at+n,1]+=x[:n]*math.sqrt((1+pan)/2)
  # Quiet stereo early reflections, rendered within cue boundaries.
  dry=data.copy()
  for delay,gain in [(.071,.10),(.113,.075),(.179,.045)]:
   d=round(delay*RATE)
   if d<len(data):data[d:]+=dry[:-d,::-1]*gain
  data*=10**(cue.get('target_rms_dbfs',-28)/20)/max(rms(data),1e-8)
  n=min(round(.7*RATE),len(data)//3);data[:n]*=np.linspace(0,1,n)[:,None]
  n=min(round(1.25*RATE),len(data)//3);data[-n:]*=np.linspace(1,0,n)[:,None]
  dry=data.copy();wav(out/(cue['id']+'-arrangement.wav'),dry)
  data*=(1-voice_envelope[lo:hi]*(1-10**(-12/20)))[:,None];data*=silence[lo:hi,None]
  score[lo:hi]+=data
  midi(out/(cue['id']+'.mid'),events)
  report.append(dict(cue,start=start,end=end,motif_index=index,form=form,note_count=len(events),model_notes=sum(e['origin']=='MusicVAE' for e in events),events=events))
 # Protect every spoken turn against cumulative music, including overlapping cues.
 margin=plan.get('dialogue_margin_db',12);adjust=1.
 for c in timeline:
  if not c.get('samples'):continue
  lo=c['a']*960;hi=min(total,lo+c['samples']);v=rms(voice[lo:hi]);m=rms(score[lo:hi])
  if m>0:adjust=min(adjust,v/(m*10**(margin/20)))
 score*=adjust
 mixed=score+voice[:,None];peak=float(np.max(np.abs(mixed),initial=0));master=min(1,10**(-2.5/20)/max(peak,1e-8))
 score*=master;voice*=master;wav(out/'Dialogue.wav',voice);wav(out/'Music.wav',score);wav(out/'Listening-preview.wav',score+voice[:,None])
 # Segment the final score at cue intervals for editable CapCut music clips.
 # Overlapping plans use one full stem to avoid duplicating summed overlaps.
 overlap=any(x['start']<y['end'] and y['start']<x['end'] for i,x in enumerate(report) for y in report[i+1:])
 for c in report:
  lo,hi=round(c['start']*RATE),round(c['end']*RATE)
  if not overlap:wav(out/(c['id']+'-capcut.wav'),score[lo:hi]);c['capcut_file']=str(out/(c['id']+'-capcut.wav'))
 write(out/'arrangement.json',{'engine':'MusicVAE motifs + explicit sample arrangement','inference_file':plan['motifs'],'inference_sha256':hashlib.sha256(Path(plan['motifs']).read_bytes()).hexdigest(),'sequence_ranking':rank,'samples':sampler.sources,'cues':report,'overlapping_cues_use_full_stem':overlap,'credits':'Piano: Simon Dalzell / Ivy Audio, Versilian Studios. Strings/pizzicato/glock: VSCO 2 Community Edition, CC0-1.0. MusicVAE: Magenta, Apache-2.0.'})
 margins=[]
 for c in timeline:
  if c.get('samples'):
   lo=c['a']*960;hi=lo+c['samples'];m=rms(score[lo:hi]);v=rms(voice[lo:hi]);margins.append({'id':c['id'],'margin_db':None if m==0 else db(v/m)})
 qa={'seconds':total/RATE,'rate':RATE,'channels_music':2,'sample_peak_dbfs':db(np.max(np.abs(score+voice[:,None]))),'music_at_silence_peak':float(np.max(np.abs(score[silence==0]),initial=0)),'minimum_dialogue_margin_db':min((x['margin_db'] for x in margins if x['margin_db'] is not None),default=None),'music_adjust_db':db(adjust),'master_gain_db':db(master),'cues':len(report),'actual_musicvae_inference':True,'listening_review':'not yet performed','dialogue_margins':margins}
 if qa['music_at_silence_peak']!=0 or qa['sample_peak_dbfs']> -2.49:raise ValueError('Audio QA failed')
 write(out/'QA-audio.json',qa)
 basis='Nguồn' if timebase=='source' else 'Mốc kế hoạch'
 lines=['# Music spotting — MusicVAE local','', 'Motif do MusicVAE sinh; phối khí bằng sampler và các bè viết rõ trong arrangement.json. Chưa nghe duyệt cảm xúc.','', f'| Cue | {basis} (s) | Bản dựng (s) | Màu / motif | Chức năng kể chuyện |','|---|---|---|---|---|']
 for c in report:lines.append(f"| {c['id']} | {c['from']}–{c['to']} | {c['start']:.2f}–{c['end']:.2f} | {c['mood']} / {c['motif_index']} | {c['purpose'].replace('|','/')} |")
 lines+=['','## Khoảng lặng','']+[f"- {s['from']}–{s['to']}s ({basis.lower()}): {s['purpose']}" for s in plan.get('silence',[])]
 lines+=['','## Nguồn','', '- MusicVAE API: https://magenta.github.io/magenta-js/music/classes/_music_vae_model_.musicvae.html','- VSCO2 CE samples (CC0): https://github.com/sgossner/VSCO-2-CE','- Piano: Simon Dalzell / Ivy Audio / Versilian Studios, Info.txt trong bộ mẫu local.']
 (out/'Music-spotting.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
 print(json.dumps({k:v for k,v in qa.items() if k!='dialogue_margins'}))
if __name__=='__main__':main()
