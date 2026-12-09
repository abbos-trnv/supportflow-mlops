"""Reproducible offline category classifier; text-only input and unseen holdout."""
import csv
import hashlib
import json
from pathlib import Path
import re
import time
import joblib
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.metrics import accuracy_score, f1_score, classification_report

ROOT=Path(__file__).resolve().parents[1]
SOURCE='https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset'
REV='430d1a89bd93bd1fa23c16f29dd53e73f0087443'


def clean(text):
    return re.sub(r'\s+',' ',text.strip().lower())


def main():
    source=ROOT/'data/bitext.csv'
    rows=list(csv.DictReader(source.open(encoding='utf-8-sig')))
    # Remove normalized duplicates BEFORE splitting. Never use flags/response/intent as features.
    unique={}
    conflicting=set()
    for row in rows:
        key=clean(row['instruction'])
        if key in unique and unique[key]['category']!=row['category']:
            conflicting.add(key)
        unique[key]=row
    records=[v for k,v in unique.items() if k not in conflicting]
    train,test=train_test_split(records,test_size=.2,random_state=42,stratify=[r['category'] for r in records])
    pipeline=Pipeline([
        ('tfidf',TfidfVectorizer(ngram_range=(1,2),min_df=2,max_features=40000,sublinear_tf=True)),
        ('classifier',LogisticRegression(C=3,max_iter=600,random_state=42,class_weight='balanced',solver='liblinear'))])
    started=time.perf_counter()
    pipeline.fit([r['instruction'] for r in train],[r['category'] for r in train])
    predicted=pipeline.predict([r['instruction'] for r in test])
    y=[r['category'] for r in test]
    version='bitext-tfidf-lr-v1'
    metadata=dict(version=version,language='en',categories=sorted(set(y)),seed=42,
        dataset=SOURCE,revision=REV,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        source_rows=len(rows),deduplicated_rows=len(records),ambiguous_texts_removed=len(conflicting),
        train_rows=len(train),test_rows=len(test),accuracy=accuracy_score(y,predicted),
        macro_f1=f1_score(y,predicted,average='macro'),training_seconds=time.perf_counter()-started,
        evaluation='Stratified 80/20 split after normalized exact deduplication; synthetic template leakage can remain.',
        limitations='English, hybrid-synthetic examples; heldout score is not production accuracy; confidence is uncalibrated.')
    (ROOT/'models').mkdir(exist_ok=True)
    joblib.dump(pipeline,ROOT/'models/model.joblib',compress=3)
    (ROOT/'models/metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    (ROOT/'models/evaluation.json').write_text(json.dumps(classification_report(y,predicted,output_dict=True),indent=2))
    # Heldout-only examples, deterministic and bounded, for demo input. Targets never enter online scoring.
    examples=[]
    for category in metadata['categories']:
        candidates=[r for r in test if r['category']==category][:4]
        examples.extend(dict(text=r['instruction'],expected_category=category) for r in candidates)
    (ROOT/'data/demo.json').write_text(json.dumps(examples,indent=2),encoding='utf-8')
    manifest={k:metadata[k] for k in ('dataset','revision','source_sha256','source_rows','train_rows','test_rows')}
    manifest.update(license='CDLA-Sharing-1.0',attribution='Bitext Innovations SL',hybrid_synthetic=True,
                    redistributed='Only heldout demonstration excerpts in demo.json; original license applies to them.')
    (ROOT/'data/manifest.json').write_text(json.dumps(manifest,indent=2))
    print(json.dumps(metadata,indent=2))


if __name__=='__main__': main()
