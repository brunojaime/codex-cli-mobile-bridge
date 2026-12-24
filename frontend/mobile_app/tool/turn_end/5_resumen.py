import json,statistics as st
R=json.load(open('resultado.json'));P=R['pausas'];F=R['fin'];M=R['ms']
malos={'b75d','cee7','dc65'}
def primero(xs,n):
    v=set();o=[]
    for x in sorted(xs,key=lambda x:(x['k'],x.get('a',0))):
        if x['k'] not in v: v.add(x['k']);o.append(x)
    return o[:n]
p15=primero([x for x in P if x['lab']=='I'],15)
f15=primero([x for x in F if x['cola']>=.3 and x['k'][:4] not in malos],15)
def pol(ps,fs,q,F_,v='cpu',th=.5):
    ms=M[v]['mediana']/1000
    cut=sum(1 for x in ps if x['L']>=F_ or (q and x['L']>=q and x['p'][v][str(q)]>th))
    d=[F_ if not q or x['p'][v][str(q)]<=th else q+ms for x in fs]
    return cut,round(1000*st.mean(d)),round(1000*st.median(d)),round(1000*max(d)),sum(z==F_ for z in d)
print('latencia ms',M)
todas=[x for x in P]; 
for nom,ps,fs in(('30 pautados',p15,f15),('TODO',todas,F),('TODO sólo I>=.55',[x for x in P if x['lab']=='I'],F),('TODO sólo C>=.55',[x for x in P if x['lab']=='C'],F)):
    print('\n##',nom,len(ps),'pausas',len(fs),'finales  (cortes, demora media, mediana, max, finales que esperan el tope)')
    for T in(.55,.8,1.,1.2,1.5): print(' Silero',T,pol(ps,fs,None,T))
    for v in('cpu','gpu'):
        for q in(.2,.55):
            for F_ in(1.,1.5,2.,3.):print(' ST',v,q,'tope',F_,pol(ps,fs,q,F_,v))
print()
for v in('cpu','gpu'):
  for q in('0.2','0.55'):
    f=[x['p'][v][q] for x in F]
    for l in'IDC':
        i=[x['p'][v][q] for x in P if x['lab']==l]
        print(v,q,l,'dice terminado',sum(z>.5 for z in i),'/',len(i),'AUC',round(sum((a>b)+.5*(a==b) for a in f for b in i)/len(f)/len(i),3),'| finales bien',sum(z>.5 for z in f),'/',len(f), '| con cola real>=.3',sum(x['p'][v][q]>.5 for x in F if x['cola']>=.3),'/',sum(x['cola']>=.3 for x in F))
