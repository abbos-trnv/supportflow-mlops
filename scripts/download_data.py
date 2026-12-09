import hashlib
import json
from pathlib import Path
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
manifest=json.loads((ROOT/'data/manifest.json').read_text())
url=manifest['dataset'].replace('https://huggingface.co/datasets/','https://huggingface.co/datasets/')+'/resolve/'+manifest['revision']+'/Bitext_Sample_Customer_Support_Training_Dataset_27K_responses-v11.csv'
path=ROOT/'data/bitext.csv'
urllib.request.urlretrieve(url,path)
assert hashlib.sha256(path.read_bytes()).hexdigest()==manifest['source_sha256'],'Dataset SHA256 differs'
print('Dataset downloaded and verified:',path)
