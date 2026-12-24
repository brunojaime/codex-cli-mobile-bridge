import mlx_whisper,glob,json,os,time,wave
out={}
t=time.time()
for p in sorted(glob.glob('wav/*.wav')):
    w=wave.open(p); d=w.getnframes()/16000
    r=mlx_whisper.transcribe(p,path_or_hf_repo='mlx-community/whisper-large-v3-turbo',language='es',word_timestamps=True,condition_on_previous_text=False)
    out[os.path.basename(p)]={'dur':d,'texto':r['text'].strip(),'palabras':[(x['word'],float(x['start']),float(x['end'])) for s in r['segments'] for x in s.get('words',[])]}
json.dump(out,open('texto.json','w'),ensure_ascii=False)
print(len(out),sum(v['dur'] for v in out.values()),time.time()-t)
