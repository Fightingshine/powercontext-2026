"""Inspect ONNX protobuf metadata only; never executes any model or inference."""
from collections import Counter
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
TYPES={1:'FLOAT32',2:'UINT8',3:'INT8',6:'INT32',7:'INT64',9:'BOOL',10:'FLOAT16'}
def fields(data):
    pos=0
    def varint():
        nonlocal pos
        value=0;shift=0
        while True:
            b=data[pos];pos+=1;value|=(b&127)<<shift
            if not b&128:return value
            shift+=7
    while pos<len(data):
        key=varint();number=key>>3;wire=key&7
        if wire==0:value=varint()
        elif wire==2:
            size=varint();value=data[pos:pos+size];pos+=size
        elif wire in (1,5):
            size=8 if wire==1 else 4;value=data[pos:pos+size];pos+=size
        else:raise ValueError('Unsupported protobuf wire type')
        yield number,value

def inspect(path):
    graph=next(v for n,v in fields(memoryview(path.read_bytes())) if n==7)
    ops=Counter();types=Counter();raw=Counter()
    for n,v in fields(graph):
        if n==1:
            op=next((bytes(x).decode() for tag,x in fields(v) if tag==4),'unknown');ops[op]+=1
        elif n==5:
            tensor=dict(fields(v));kind=TYPES.get(tensor.get(2),'OTHER');types[kind]+=1
            raw[kind]+=len(tensor.get(9,b''))
    return {'file':path.name,'initializerCountByType':dict(types),'initializerRawBytesByType':dict(raw),'nodeOperatorCounts':dict(ops)}
models=ROOT/'public/models/Xenova/bge-small-zh-v1.5/onnx'
results=[inspect(models/name) for name in ['model.onnx','model_fp16.onnx','model_quantized.onnx']]
assert results[0]['initializerCountByType'].get('FLOAT32',0)>0
assert results[1]['initializerCountByType'].get('FLOAT16',0)>0
assert results[2]['initializerCountByType'].get('INT8',0)+results[2]['initializerCountByType'].get('UINT8',0)>0
(ROOT/'artifacts/precision-inspection.json').write_text(json.dumps({'method':'Read ONNX protobuf metadata; no inference','models':results},ensure_ascii=False,indent=2)+'\n')
for r in results:print(r['file'],r['initializerCountByType'],{k:v for k,v in r['nodeOperatorCounts'].items() if 'Quant' in k or 'Integer' in k})
