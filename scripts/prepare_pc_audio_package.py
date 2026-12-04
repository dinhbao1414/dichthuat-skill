"""Split the final dialogue stem into editable utterances for CapCut PC.
No video render or cloud calls. Exact reconstruction is verified byte-for-byte.
Usage: python prepare_pc_audio_package.py timeline.json score_dir output_dir
"""
import argparse,json,wave,hashlib
from pathlib import Path

def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def write(p,x):Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf8')
def main():
 p=argparse.ArgumentParser();p.add_argument('timeline',type=Path);p.add_argument('score',type=Path);p.add_argument('output',type=Path)
 p.add_argument('--dry',action='store_true',help='Use Dialogue.wav with no music stems')
 a=p.parse_args()
 timeline=read(a.timeline);arrangement=None if a.dry else read(a.score/'arrangement.json')
 with wave.open(str(a.score/'Dialogue.wav'),'rb') as w:
  if (w.getframerate(),w.getnchannels(),w.getsampwidth())!=(24000,1,2):raise ValueError('Expected final mono PCM16 dialogue at24k')
  original=w.readframes(w.getnframes())
 a.output.mkdir(parents=True,exist_ok=False);rebuilt=bytearray(len(original));dialogue=[]
 for c in timeline:
  if not c['samples']:continue
  start=c['a']*960*2;end=start+c['samples']*2;blob=original[start:end]
  if end>len(original) or any(rebuilt[start:end]):raise ValueError('Overlapping/out-of-range speech')
  dest=a.output/f"voice-{str(c['id']).zfill(3)}-{c['role']}.wav"
  with wave.open(str(dest),'wb') as w:w.setparams((1,2,24000,0,'NONE','not compressed'));w.writeframes(blob)
  rebuilt[start:end]=blob
  dialogue.append({'id':str(c['id']),'role':c['role'],'file':str(dest.resolve()),'start_seconds':c['a']/25,'duration_seconds':c['samples']/24000,'start_us':c['a']*40000,'duration_us':round(c['samples']/24000*1e6),'ja':c['ja'],'vi':c['vi']})
 if original!=rebuilt:raise ValueError('Dialogue reconstruction differs; unexplained audio outside voiced cues')
 music=[]
 if arrangement is None:
  pass
 elif arrangement['overlapping_cues_use_full_stem']:
  music=[{'id':'MIX','file':str((a.score/'Music.wav').resolve()),'start_seconds':0,'duration_seconds':len(original)/48000}]
 else:
  for c in arrangement['cues']:music.append({'id':c['id'],'file':c['capcut_file'],'start_seconds':c['start'],'duration_seconds':c['end']-c['start'],'purpose':c['purpose']})
 for m in music:m['start_us']=round(m['start_seconds']*1e6);m['duration_us']=round(m['duration_seconds']*1e6)
 result={'mode':'CapCut PC editable timeline assets; no video rendering','seconds':len(original)/48000,'dialogue_reconstruction_sha256':hashlib.sha256(original).hexdigest(),'dialogue_reconstruction_exact':True,'full_dialogue':str((a.score/'Dialogue.wav').resolve()),'full_music':None if a.dry else str((a.score/'Music.wav').resolve()),'dialogue':dialogue,'music':music,'timeline':str(a.timeline.resolve()),'notes':['Music cue files already contain fades, silence and ducking. Use volume1.0; do not duplicate with full_music.','Use either utterance clips OR full_dialogue, never both.','No content or speaker QA is implied by successful byte reconstruction.']}
 write(a.output/'pc-audio-package.json',result);print(json.dumps({'output':str(a.output),'dialogue_clips':len(dialogue),'music_clips':len(music),'reconstruction_exact':True}))
if __name__=='__main__':main()
