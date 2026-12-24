import json,time,sys
import numpy as np, onnxruntime as ort
from transformers import WhisperFeatureExtractor
T=json.load(open('texto.json'));P=json.load(open('pausas.json'));pts=json.load(open('puntos.json'))
# Etiquetas puestas leyendo el texto, antes de correr el modelo
C={2,5,10,23,26,29,35,40,42,46,47,49,52,53,57,58,63,64,65,89,94,95,98,111,131,132,133,141,142,149,152,154,157,159,160,161,167,168,174}
D={13,16,18,20,22,25,27,28,32,33,51,55,56,60,68,69,79,81,82,83,84,92,93,99,101,105,115,118,121,122,125,127,128,129,130,134,135,137,138,144,150,151,153,165,171}
lab=lambda i:'C' if i in C else 'D' if i in D else 'I'
fe=WhisperFeatureExtractor(chunk_length=8)
def ses(f):
    o=ort.SessionOptions(); o.intra_op_num_threads=1; o.inter_op_num_threads=1; o.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(f,o,providers=['CPUExecutionProvider'])
S={v:ses(f'modelo/smart-turn-v3.2-{v}.onnx') for v in('cpu','gpu')}
Y={k:np.load(f'wav/{k[:-4]}.npy').astype(np.float32)/32768 for k in P}
ts={'cpu':[],'gpu':[]}
def prob(k,t,v='cpu'):
    x=Y[k][:int(t*16000)][-128000:]; x=np.pad(x,(128000-len(x),0)); a=time.perf_counter()
    f=fe(x,sampling_rate=16000,return_tensors='np',padding='max_length',max_length=128000,truncation=True,do_normalize=True).input_features.astype(np.float32)
    p=float(S[v].run(None,{'input_features':f})[0][0].item()); ts[v].append((time.perf_counter()-a)*1000); return p
notas={}
for k,d in P.items():
    if d['fin'] is None: continue
    dur=T[k]['dur']; ps=[(a,b) for a,b in d['pausas'] if b<dur and b-a>=.2]
    voces=[b for a,b in d['pausas'] if b<dur]
    fin=min(d['fin'],dur)
    if d['fin']>dur+.15: print('excluida: la cola de fondo contiene voz',k[:4]); continue
    notas[k]=dict(ps=ps,fin=fin,cola=dur-fin)
QS=(.2,.55)
R={'pausas':[], 'fin':[]}
L={(k,round(a,3)):lab(i) for i,(k,a,b) in enumerate(pts)}
for k,n in notas.items():
    for a,b in n['ps']:
        R['pausas'].append(dict(k=k,a=a,L=b-a,lab=L.get((k,round(a,3)),'-'),p={v:{str(q):prob(k,a+q,v) if b-a>=q else None for q in QS} for v in S}))
    R['fin'].append(dict(k=k,cola=n['cola'],p={v:{str(q):prob(k,n['fin']+q,v) for q in QS} for v in S}))
R['ms']={v:dict(mediana=float(np.median(t)),p95=float(np.percentile(t,95)),n=len(t)) for v,t in ts.items()}
json.dump(R,open('resultado.json','w'))
print(R['ms'],len(R['pausas']),len(R['fin']),'colas>=.55',sum(f['cola']>=.55 for f in R['fin']),'>=.3',sum(f['cola']>=.3 for f in R['fin']))
