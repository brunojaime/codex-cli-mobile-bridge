"""Porta de VoiceActivityTracker (voice_activity.dart) con el mismo Silero de la app."""
import sys,json,glob,os,time,math,wave
from multiprocessing import Pool
import numpy as np, sherpa_onnx
M=os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../assets/vad/silero_vad.onnx')
F=512; DT=0.032
def leer(p):
    w=wave.open(p); return np.frombuffer(w.readframes(w.getnframes()),dtype=np.int16)
def voz(x16):
    c=sherpa_onnx.VadModelConfig(); c.silero_vad.model=M; c.silero_vad.threshold=.5
    c.silero_vad.min_speech_duration=.064; c.silero_vad.min_silence_duration=.096
    c.silero_vad.window_size=512; c.silero_vad.max_speech_duration=600; c.sample_rate=16000; c.num_threads=1
    v=sherpa_onnx.VoiceActivityDetector(c,30)
    floor=-70.; known=False; run=gap=0; out=[]
    for i in range(0,len(x16)-F+1,F):
        s=x16[i:i+F].astype(np.float64); r=math.sqrt((s*s).mean())
        lv=-160 if r<=0 else 20*math.log10(r/32768)
        v.accept_waveform((s/32768).astype(np.float32)); m=v.is_speech_detected()
        while not v.empty(): v.pop()
        if not known: floor=min(lv,-40) if m else lv; known=True
        vz=m and lv>floor+(1 if run>0 else 1.5)
        if lv>=-90:
            if not m and lv<floor: floor+=(lv-floor)*.3
            elif not m: floor=min(lv,floor+3*DT)
        if vz: run+=1+gap; gap=0
        elif run>0:
            gap+=1
            if gap*DT>.16: run=gap=0
        out.append(vz)
    return out
def f(p):
    x=leer(p); n=len(x)
    # cola: 4 s del ruido de fondo de la misma nota (los 0,2 s más callados, en espejo)
    fr=x[:n//3200*3200].reshape(-1,3200).astype(float); q=x[:0]
    if len(fr):
        k=int(np.argmin((fr**2).mean(1)+ (np.abs(fr).max(1)==0)*1e12)); b=x[k*3200:(k+1)*3200]
        q=np.tile(np.concatenate([b,b[::-1]]),10)
    y=np.concatenate([x,q]); v=voz(y)
    ps=[];ini=None;last=None
    for i,s in enumerate(v):
        if s:
            if last is not None and i-last>1: ps.append(((last+1)*DT,i*DT))
            last=i
            if ini is None: ini=i*DT
    np.save('wav/'+os.path.basename(p)[:-4]+'.npy',y)
    return os.path.basename(p),{'dur':n/16000,'ini':ini,'fin':None if last is None else (last+1)*DT,'pausas':ps}
if __name__=='__main__':
    t=time.time()
    with Pool(4) as P: r=dict(P.map(f,sorted(glob.glob('wav/*.wav'))))
    json.dump(r,open('pausas.json','w')); print(time.time()-t)
    al=[b-a for d in r.values() for a,b in d['pausas']]
    T=json.load(open('texto.json'))
    json.dump([(k,a,b) for k in sorted(r) if r[k]['fin'] is not None for a,b in r[k]['pausas'] if b-a>=.55 and b<T[k]['dur']],open('puntos.json','w'))
    print(len(r),'pausas>=.2',sum(z>=.2 for z in al),'>=.55',sum(z>=.55 for z in al),'>=1',sum(z>=1 for z in al),'>=2',sum(z>=2 for z in al), 'notas con >=.55',sum(any(b-a>=.55 for a,b in d['pausas']) for d in r.values()))
