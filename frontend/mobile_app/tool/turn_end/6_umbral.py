import json,statistics as st,random
R=json.load(open('resultado.json'));P=R['pausas'];F=R['fin']
ks=sorted({x['k'] for x in F}); ms=.033; q='0.55'
TH=[.5,.6,.7,.8,.85,.9,.93,.95,.97,.98,.99]
def ev(K,th,cap,lab=None):
    c=b=0
    for x in P:
        if x['k'] in K and x['L']>=.55 and (lab is None or x['lab']==lab):
            b+=1; c+= x['L']>=cap or x['p']['cpu'][q]>th
    d=[.55+ms if x['p']['cpu'][q]>th else cap for x in F if x['k'] in K]
    return b,c,st.mean(d)*1000-550
print('exploratorio, todo el conjunto: umbral, tope -> base, cortes, demora extra media | sólo I | finales que esperan')
for cap in(1.5,2.):
    for th in TH: print(cap,th,ev(ks,th,cap),ev(ks,th,cap,'I')[:2],sum(x['p']['cpu'][q]<=th for x in F))
# validación cruzada 5 partes por nota x 20
random.seed(1);tot=[]
for rep in range(20):
    s=ks[:];random.shuffle(s);B=C=BI=CI=0;D=0
    for i in range(5):
        te=set(s[i::5]);tr=set(s)-te
        o=[(ev(tr,th,cap)[1],th,cap) for cap in(1.,1.5,2.) for th in TH if ev(tr,th,cap)[2]<=100]
        _,th,cap=min(o);b,c,d=ev(te,th,cap);B+=b;C+=c;D+=d*len(te);b,c,_=ev(te,th,cap,'I');BI+=b;CI+=c
    tot.append((C/B,CI/BI,D/len(s)))
print('validado aparte: queda de cortes',[round(st.mean(z),3) for z in zip(*tot)],'rango',[(round(min(z),2),round(max(z),2)) for z in zip(*tot)])
L=[x['L'] for x in P]
for T in(.55,.65,.8,1.):print('Silero',T,'cortes',sum(z>=T for z in L),'que NO se reunen (pausa>T+3 s)',sum(z>=T+3 for z in L))
print('ST .55 tope 2: no se reunen',sum((x['L']>=3.583) if (x['L']>=.55 and x['p']['cpu'][q]>.5) else x['L']>=5 for x in P))
print('notas cortadas al menos una vez: base',len({x['k'] for x in P if x['L']>=.55}),'ST',len({x['k'] for x in P if x['L']>=.55 and(x['L']>=2 or x['p']['cpu'][q]>.5)}),'Silero .65',len({x['k'] for x in P if x['L']>=.65}),'/',len(ks))
# por nota: bootstrap de la reducción
r=[]
for _ in range(2000):
    K=random.choices(ks,k=len(ks));b=c=0
    for k in K:
        z=E[k] if 'E' in globals() else None
        if z is None:
            E={k:ev({k},.5,2.)[:2] for k in ks}; z=E[k]
        b+=z[0];c+=z[1]
    r.append(1-c/b)
r.sort();print('reducción ST 0.5 tope 2, IC95 por nota',round(r[50],2),round(r[1950],2))
