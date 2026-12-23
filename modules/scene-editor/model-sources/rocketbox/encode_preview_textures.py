from pathlib import Path
import struct,json,io,hashlib,sys
from PIL import Image,ImageChops
ROOT=Path(sys.argv[1]).resolve()
p=ROOT/'converted/rocketbox-male-adult-01.glb';raw=p.read_bytes();n=struct.unpack_from('<I',raw,12)[0];doc=json.loads(raw[20:20+n]);binary=raw[28+n:]
original=ROOT/'converted/rocketbox-male-adult-01-full-png.glb'
if not original.exists():original.write_bytes(raw)
images={};report=[]
for i,im in enumerate(doc['images']):
 v=doc['bufferViews'][im['bufferView']];before=binary[v.get('byteOffset',0):v.get('byteOffset',0)+v['byteLength']];image=Image.open(io.BytesIO(before));image.load();mode=image.mode;size=image.size
 out=io.BytesIO();change='lossless PNG optimization only'
 if i in (2,5):
  assert image.mode=='RGB';image.save(out,format='JPEG',quality=88,subsampling=2,optimize=True);im['mimeType']='image/jpeg';change='Opaque base color re-encoded JPEG quality88, full2048x2048; lossy RGB/chroma encoding disclosed'
 else:
  if image.mode=='RGB':
   r,g,b=image.split()
   if ImageChops.difference(r,g).getbbox() is None and ImageChops.difference(r,b).getbbox() is None:image=r;change='Lossless grayscale PNG; exact per-pixel RGB equality verified'
  image.save(out,format='PNG',optimize=True,compress_level=9)
 after=out.getvalue();check=Image.open(io.BytesIO(after));assert check.size==size
 if i not in (2,5):assert check.convert(mode).tobytes()==Image.open(io.BytesIO(before)).tobytes()
 images[im['bufferView']]=after;report.append({'imageIndex':i,'name':im['name'],'mimeType':im['mimeType'],'sourceBytes':len(before),'resultBytes':len(after),'dimensions':size,'changes':change,'sourceEncodedSha256':hashlib.sha256(before).hexdigest(),'resultEncodedSha256':hashlib.sha256(after).hexdigest(),'decodedPixelsEqual':i not in (2,5)})
 report[-1]['sourceDecodedRgbaSha256']=hashlib.sha256(Image.open(io.BytesIO(before)).convert('RGBA').tobytes()).hexdigest()
 report[-1]['resultDecodedRgbaSha256']=hashlib.sha256(check.convert('RGBA').tobytes()).hexdigest()
 if i not in (2,5):assert report[-1]['sourceDecodedRgbaSha256']==report[-1]['resultDecodedRgbaSha256']
 print(report[-1],flush=True)
new_binary=bytearray()
for i,view in enumerate(doc['bufferViews']):
 payload=images[i] if i in images else binary[view.get('byteOffset',0):view.get('byteOffset',0)+view['byteLength']]
 new_binary.extend(b'\0'*((-len(new_binary))%4));view['byteOffset']=len(new_binary);view['byteLength']=len(payload);new_binary.extend(payload)
doc['buffers'][0]['byteLength']=len(new_binary);new_binary.extend(b'\0'*((-len(new_binary))%4));j=json.dumps(doc,separators=(',',':'),ensure_ascii=False).encode();j=j.ljust((len(j)+3)//4*4,b' ')
result=struct.pack('<4sII',b'glTF',2,28+len(j)+len(new_binary))+struct.pack('<I4s',len(j),b'JSON')+j+struct.pack('<I4s',len(new_binary),b'BIN\0')+new_binary
assert len(result)<=16*1024*1024, 'Preview export exceeds unchanged16MiB limit'
path=ROOT/'converted/rocketbox-male-adult-01-preview.glb';path.write_bytes(result)
record={'files':report,'glbBytes':len(result),'glbSha256':hashlib.sha256(result).hexdigest(),'sourceGlbSha256':hashlib.sha256(raw).hexdigest(),'within16MiB':len(result)<=16*1024*1024,'meshAndAccessorPayloadsUnchanged':True}
(ROOT/'converted/preview-encoding-report.json').write_text(json.dumps(record,indent=2));print('AW_REENCODE',json.dumps(record),flush=True)
