"""Reproducible offline V1.5 retrieval evaluation; never opens the production DB."""
import argparse
import asyncio
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def validate(data, split):
    assert data['version'] == '1.5' and data['split'] == split and data['synthetic'] is True
    docs, questions = data['documents'], data['questions']
    assert docs and questions
    ids, chunks = set(), {}
    for doc in docs:
        assert doc['id'] not in ids and doc['id'] and doc['name'].strip() and doc['chunks']
        ids.add(doc['id'])
        for i, body in enumerate(doc['chunks'], 1):
            assert isinstance(body, str) and body.strip()
            chunks[f"{doc['id']}:c{i}"] = body
    qids, texts = set(), set()
    for q in questions:
        assert q['id'] not in qids and q['question'].strip() not in texts
        qids.add(q['id']); texts.add(q['question'].strip())
        assert q['category'] in {'ordinary', 'similar_identifier', 'cross_document', 'multi_hop', 'unanswerable'}
        assert len(q['gold']) == len(set(q['gold'])) and set(q['gold']) <= chunks.keys()
        assert bool(q['gold']) == (q['category'] != 'unanswerable')
    return chunks


def ranking_metrics(gold, hits, k=4):
    """Binary relevance, deduplicated by chunk ID; gold must be nonempty."""
    gold = set(gold)
    if not gold or k < 1:
        raise ValueError('nonempty gold and positive k required')
    seen = set(); rel = []
    for hit in hits[:k]:
        rel.append(int(hit in gold and hit not in seen)); seen.add(hit)
    found = sum(rel)
    dcg = sum(x / math.log2(i + 2) for i, x in enumerate(rel))
    ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(gold))))
    return {'hit': float(found > 0), 'recall': found / len(gold),
            'mrr': next((1 / (i + 1) for i, x in enumerate(rel) if x), 0.0), 'ndcg': dcg / ideal}


def summarize(rows):
    answerable = [r for r in rows if r['gold']]
    negative = [r for r in rows if not r['gold']]
    metrics = [ranking_metrics(r['gold'], r['hits']) for r in answerable]
    avg = lambda values: sum(values) / len(values) if values else None
    latencies = sorted(r['elapsed_ms'] for r in rows)
    refs = [x for r in rows for x in r['source_checks']]
    return {'answerable': len(answerable), 'unanswerable': len(negative),
            **{name+'@4': avg([m[name] for m in metrics]) for name in ('hit','recall','mrr','ndcg')},
            'unanswerable_empty_rate': avg([not r['hits'] for r in negative]),
            'answerable_empty_rate': avg([not r['hits'] for r in answerable]),
            'source_exact_substring_rate': avg(refs), 'source_checked': len(refs),
            'latency_ms_p50': statistics.median(latencies) if latencies else None,
            'latency_ms_p95': latencies[math.ceil(.95*len(latencies))-1] if latencies else None,
            'ttft_ms': None}


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='write complete JSON results')
    args = parser.parse_args()
    datasets = {s: json.loads((ROOT / 'backend/tests/fixtures' / f'rag_v15_{s}.json').read_text(encoding='utf-8')) for s in ('dev','test')}
    bodies = {s: validate(d, s) for s,d in datasets.items()}
    assert not (set(bodies['dev']) & set(bodies['test']))
    with tempfile.TemporaryDirectory(prefix='folio-v15-') as directory:
        os.environ.update(DATA_DIR=directory, EMBEDDING_MODEL='local-hash-v1', MIN_SCORE='0.17', TOP_K='4', ADVANCED_RAG='false')
        sys.path.insert(0, str(ROOT / 'backend'))
        from app import hybrid, rag
        from app.advanced_rag import RetrievalOptions, search
        from app.db import Base, DB, User, Library, Document, Chunk, engine
        Base.metadata.create_all(engine); hybrid.initialize()
        with DB.begin() as db:
            db.add(User(id='bench', name='bench', password='disabled')); db.flush()
            for split, data in datasets.items():
                db.add(Library(id=split, name=split, owner='bench')); db.flush()
                for doc in data['documents']:
                    db.add(Document(id=doc['id'], library=split, name=doc['name'], count=len(doc['chunks']), state='ready', space=rag.SPACE)); db.flush()
                    for i, body in enumerate(doc['chunks'], 1):
                        db.add(Chunk(id=f"{doc['id']}:c{i}", doc=doc['id'], page=1, seq=i, body=body, vector=rag.local_vector(body)))
                    db.flush(); hybrid.index_doc(db, doc['id'])
        options = RetrievalOptions()
        variants = {'legacy': None, 'advanced': options}
        for field in ('rewrite','multi_query','rerank','parent_child','compress','deduplicate','confidence'):
            variants['no_'+field] = replace(options, **{field: False})
        async def evaluate():
            results = {}
            for split, data in datasets.items():
                results[split] = {}
                for name, opt in variants.items():
                    rows = []
                    for q in data['questions']:
                        started = time.perf_counter()
                        if opt is None:
                            hits = await rag.search('bench', split, q['question'])
                        else:
                            hits, _ = await search('bench', split, q['question'], opt)
                        elapsed = (time.perf_counter()-started)*1000
                        rows.append({'id': q['id'], 'category': q['category'], 'gold': q['gold'],
                                     'hits': [h['id'] for h in hits], 'elapsed_ms': elapsed,
                                     'source_checks': [bool(h['text']) and h['id'] in bodies[split] and h['text'] in bodies[split][h['id']] for h in hits]})
                    categories = sorted({r['category'] for r in rows})
                    results[split][name] = {'summary': summarize(rows), 'categories': {c: summarize([r for r in rows if r['category']==c]) for c in categories}, 'rows': rows}
            return results
        try:
            results = asyncio.run(evaluate())
        finally:
            engine.dispose()
    output = {'metadata': {'embedding': 'local-hash-v1', 'k': 4, 'min_score': .17, 'ttft_ms': None, 'synthetic': True}, 'results': results}
    if args.output:
        args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    for split, variants in results.items():
        for name, data in variants.items():
            print(split, name, json.dumps(data['summary'], ensure_ascii=False))


if __name__ == '__main__':
    run()
