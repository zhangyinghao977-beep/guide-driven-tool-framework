"""Pinned quantized all-MiniLM-L6-v2 encoder, 2 CPU threads."""
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
class Encoder:
 def __init__(self,path):
  self.tok=Tokenizer.from_file(str(path/"tokenizer.json"))
  opt=ort.SessionOptions();opt.intra_op_num_threads=2;opt.inter_op_num_threads=1
  self.s=ort.InferenceSession(str(path/"model.onnx"),sess_options=opt,providers=["CPUExecutionProvider"])
  self.names={x.name for x in self.s.get_inputs()}
 def encode(self,texts):
  enc=self.tok.encode_batch(texts)
  width=max(len(e.ids) for e in enc)
  if width>128:raise ValueError("unexpected input width")
  def pad(x):return x+[0]*(width-len(x))
  arr={"input_ids":np.array([pad(e.ids) for e in enc],dtype=np.int64),"attention_mask":np.array([pad(e.attention_mask) for e in enc],dtype=np.int64),"token_type_ids":np.array([pad(e.type_ids) for e in enc],dtype=np.int64)}
  hidden=self.s.run(None,{k:v for k,v in arr.items() if k in self.names})[0]
  assert hidden.ndim==3 and hidden.shape[-1]==384
  mask=arr["attention_mask"][:,:,None].astype(np.float32)
  vec=(hidden*mask).sum(axis=1)/mask.sum(axis=1)
  return np.ascontiguousarray(vec/np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),1e-12),dtype=np.float32)
