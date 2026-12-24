import hashlib,subprocess,glob,os
seen={}
for p in sorted(glob.glob('audios/*/*')):
    h=hashlib.sha256(open(p,'rb').read()).hexdigest()
    if h in seen: continue
    seen[h]=p; o=f'wav/{h[:10]}.wav'
    if not os.path.exists(o): subprocess.run(['ffmpeg','-v','error','-y','-i',p,'-ac','1','-ar','16000','-c:a','pcm_s16le',o])
