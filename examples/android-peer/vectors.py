"""Portable v1 signature fixture verification. Public demo values only. No ADB."""
from pathlib import Path
import hmac
import hashlib
import json
import sys
path = Path(__file__).with_name("vectors.json")
token = "0123456789abcdef" * 4
nonce = "123456789abcdef0" * 2
def sign(data):
    return hmac.new(token.encode("ascii"), data, hashlib.sha256).hexdigest()
rows = []
for index, target in enumerate(("/sample","/sample?empty=1","/sample?fps=59.25&cpu=28.00&hold=2500&pkg=io.pulselab.example","/sample?hold=0")):
    n = nonce[:-1]+str(index)
    packet = dict(ok=True,protocol=1,role="monitor",elapsed_ms=1000*(index+1),ip="",
        charging=False,battery_status=3,voltage_mv=4000,current_raw_ma=-750,
        wants_preview=True,preview_ms=1000,local_capable=False,label="联调样本")
    raw = json.dumps(packet,ensure_ascii=False,separators=(',',':')).encode('utf8')
    rows.append(dict(target=target,nonce=n,request_signature=sign((target+"\n"+n).encode('utf8')),
            response_body_utf8=raw.decode("utf8"),response_content_length=len(raw),
            response_signature=sign(n.encode('ascii')+raw)))
doc=dict(test_only=True, token_utf8=token, cases=rows)
if sys.argv[1:]==['--create']:
    path.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
if doc != json.loads(path.read_text(encoding="utf-8-sig")):
    raise SystemExit("Different HMAC fixture or byte serialization")
print("4 v1 request and response vectors verified")
