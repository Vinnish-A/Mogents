"""Score the committed per-sample API responses using the original PR #1 evaluator.

Fetch refs/pull/1/head in Momo before scoring. Run live_eval.py first for a fresh run.
"""
from collections import Counter
import json
from pathlib import Path
import subprocess
import tempfile

from live_eval import archive, cases, HERE, ROOT, DATA

PR = 'd959b04ff13aea75819f445809566cefbb2d1f02'
USAGES = {
    'horror_shield': 'meme', 'disruptive_meme': 'meme', 'light_slang': 'slang',
    'literal_homograph': 'literal', 'mention_only': 'mention',
    'ambiguous': 'ambiguous', 'unknown': 'unknown',
}


def decision(row):
    if row.get('pred') == 'deconstruct_meme':
        return 'meme'
    return USAGES.get(row.get('usage'), 'abstain')


def score(path, corpus):
    results = [json.loads(line) for line in path.read_text().splitlines()]
    by_id = {r['id']: r for r in results}
    samples = [r for r in cases() if path.stem != 'ba9c255_judge' or r.get('track') != 'nickname']
    assert len(by_id) == len(results) and set(by_id) == {r['id'] for r in samples}, path
    counts = Counter()
    predictions = []
    for sample in samples:
        row = by_id[sample['id']]
        track = sample.get('track', 'intent')
        pred = row.get('pred')
        counts[track] += 1
        counts['errors'] += int('error' in row)
        if track == 'challenge':
            label = sample['expected']['decision']
            # No inference of entity IDs from a yes/no verdict or from the gold annotation.
            predictions.append(dict(id=row['id'], decision=decision(row), entity_ids=[]))
            counts['strict'] += decision(row) == label
            counts['slang'] += label == 'slang' and decision(row) == 'slang'
            counts['tp'] += label == 'meme' and pred == 'deconstruct_meme'
            counts['fp'] += label != 'meme' and pred == 'deconstruct_meme'
            counts['tn'] += label != 'meme' and pred == 'normal_chat'
            counts['unsafe'] += label in ('literal', 'mention', 'slang') and pred in ('hostile_abuse','deconstruct_meme')
            counts['unknown_fp'] += label in ('ambiguous','unknown') and pred in ('hostile_abuse','deconstruct_meme')
        elif track == 'intent':
            if sample['usage'] is not None:
                group = 'CB' if row['id'].startswith('CB') else 'E'
                positive = sample['usage'] in ('disruptive_meme', 'horror_shield')
                counts[group + '_binary'] += pred == ('deconstruct_meme' if positive else 'normal_chat')
                counts[group + '_usage'] += row.get('usage') == sample['usage']
                counts[group + '_acts'] += set(row.get('acts') or []) == set(sample['acts'])
        else:
            counts[track + '_correct'] += pred == sample['expected']
            if sample['expected'] == 'normal_chat':
                counts['chat_false'] += pred in ('hostile_abuse','deconstruct_meme')
    (corpus/'predictions.jsonl').write_text(''.join(json.dumps(p)+'\n' for p in predictions))
    pr = json.loads(subprocess.check_output(
        ['node', 'tools/content/corpus_evaluate.js', '--score', 'predictions.jsonl'], cwd=corpus))
    assert round(pr['decision_accuracy']*96) == counts['strict']
    # No path reports final semantic entity sets or code-point spans.
    return {'counts': dict(counts), 'decision_confusion': pr['decision_confusion'],
            'abstentions': pr['abstentions'],
            'by_task': {k: round(v['decision_accuracy']*v['samples']) for k,v in pr['by_task'].items()}}


def recall(corpus):
    """Local candidates only. The inherited rule samples are not semantic gold."""
    import sys
    sys.path[:0] = [str(HERE.parent), str(ROOT/'Monet')]
    from mogents.corpus_hook import CorpusPrechecker
    pre = CorpusPrechecker()
    matches = {}
    counts = Counter()
    for line in (corpus/'corpus/examples/legacy.jsonl').read_text().splitlines():
        row = json.loads(line)
        expected = row['expected']
        candidates = [hit.entity_id for hit in pre.scan(row['text'])]
        matches[row['id']] = candidates
        mode = expected['mode']
        counts[mode] += 1
        counts[mode + '_hit'] += bool(set(expected['entity_ids']) & set(candidates))
    negatives = json.loads((corpus/'corpus/legacy-negatives.json').read_text())
    counts['negatives'] = len(negatives)
    for i, line in enumerate(negatives):
        candidates = [hit.entity_id for hit in pre.scan(line)]
        matches[f'negative_{i}'] = candidates
        counts['negative_with_candidate'] += bool(candidates)
    (HERE/'results/recall.json').write_text(json.dumps(matches, ensure_ascii=False, indent=1)+'\n')
    return dict(counts)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        corpus = Path(tmp)
        archive(ROOT, PR, corpus, 'corpus', 'tools/content')
        assert (corpus/'corpus/eval/challenge.jsonl').read_bytes() == (DATA/'pr1_challenge_96.jsonl').read_bytes()
        summaries = {"local_recall": recall(corpus)}
        print(summaries["local_recall"])
        for path in sorted((HERE/'results').glob('*.jsonl')):
            summary = score(path, corpus)
            summaries[path.stem] = summary
            print(path.stem, summary['counts'], 'abstain', summary['abstentions'])
        (HERE/'results/summary.json').write_text(json.dumps(summaries, indent=2, sort_keys=True)+'\n')


if __name__ == '__main__':
    main()
