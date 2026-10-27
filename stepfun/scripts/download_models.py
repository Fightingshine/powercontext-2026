"""Fetch and hash pinned public models. This script never runs inference."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'Xenova/bge-small-zh-v1.5'
REVISION = '75c43b069aac4d136ba6bc1122f995fedcfd2781'
FILES = ['config.json', 'tokenizer.json', 'tokenizer_config.json', 'special_tokens_map.json',
         'onnx/model.onnx', 'onnx/model_fp16.onnx', 'onnx/model_quantized.onnx']

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as source:
        while chunk := source.read(1024*1024): h.update(chunk)
    return h.hexdigest()

def main():
    with urllib.request.urlopen(f'https://huggingface.co/api/models/{MODEL}/revision/{REVISION}?blobs=true', timeout=30) as r:
        metadata = json.load(r)
    expected = {f['rfilename']: f for f in metadata['siblings']}
    root = ROOT / 'public/models' / MODEL
    logs = ROOT / '.runtime'
    logs.mkdir(exist_ok=True)
    def fetch(name):
        target=root/name
        target.parent.mkdir(parents=True,exist_ok=True)
        info=expected[name]
        if not target.exists() or target.stat().st_size != info['size']:
            part=target.with_suffix(target.suffix+'.part')
            print('Downloading / resuming',name,flush=True)
            offset=part.stat().st_size if part.exists() else 0
            if offset > info['size']: raise ValueError('Partial file too large: '+name)
            block=2*1024*1024
            ranges=list(range(offset,info['size'],block))
            def segment(start):
                end=min(start+block-1,info['size']-1)
                piece=logs/(target.name+'.'+str(start)+'.segment')
                needed=end-start+1
                for attempt in range(4):
                    have=piece.stat().st_size if piece.exists() else 0
                    if have==needed:return piece
                    if have>needed:raise ValueError('Invalid range response')
                    fragment=piece.with_suffix('.transfer')
                    with (logs/(target.name+'.'+str(start)+'.log')).open('w') as log:
                        result=subprocess.run(['curl','--fail','--location','--range',f'{start+have}-{end}',
                            '--connect-timeout','30','--max-time','180','--output',str(fragment),
                            f'https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}?download=true'],stderr=log)
                    if fragment.exists() and fragment.stat().st_size <= needed-have:
                        with piece.open('ab') as output:output.write(fragment.read_bytes())
                        fragment.unlink()
                    if result.returncode==0 and piece.stat().st_size==needed:return piece
                raise RuntimeError('Download retries exhausted: '+name)
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                pieces=list(pool.map(segment,ranges))
            with part.open('ab') as output:
                for piece in pieces:output.write(piece.read_bytes())
            if part.stat().st_size != info['size']: raise ValueError('File size mismatch: '+name)
            part.replace(target)
        sha=digest(target)
        upstream=info.get('lfs',{}).get('sha256')
        if upstream and sha != upstream: raise ValueError('SHA-256 mismatch: '+name)
        print('Verified',name,flush=True)
        return {'path':name,'bytes':target.stat().st_size,'sha256':sha,'upstream_sha256':upstream}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        records=list(pool.map(fetch,FILES))
    manifest={'model':MODEL,'revision':REVISION,'source':f'https://huggingface.co/{MODEL}/tree/{REVISION}',
              'upstream':'https://huggingface.co/BAAI/bge-small-zh-v1.5','license':'MIT','dimension':512,
              'pooling':'cls','normalize':True,'files':records}
    (ROOT/'model-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Pinned model assets ready.',flush=True)
if __name__ == '__main__': main()
