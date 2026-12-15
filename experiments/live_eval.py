"""Run synthetic samples through the mounted Momo API. Use --revision a856f7b for the previous route."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / 'mogents/data/eval'
ROOT = HERE.parents[1]


def cases():
    for path in [DATA/'pr1_challenge_96.jsonl', DATA/'realistic_stream_eval.jsonl', HERE/'intent_examples.jsonl']:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if 'text' in row:
                row.update(track='challenge', input=row['text'])
            yield row


def play(client, sid, row):
    text = row['input']
    if row.get('track') == 'nickname':
        out = client.post('/api/name', json={'sid': sid, 'name': text}).json()
        return dict(pred=out['verdict'], category=out.get('category'))
    recent = [{'user': c['speaker'], 'text': c['text']} if isinstance(c, dict) else {'text': c}
              for c in row['context']]
    out = client.post('/api/mogents/turn', json={
        'sid': sid, 'kind': 'chat', 'stage': row.get('stage', 2), 'must': True,
        'name': '阿青', 'msgs': [{'self': True, 'text': text}], 'recent': recent,
        'search': 2 <= len(text) <= 30,
    }).json()
    if not out.get('ok') and out.get('why') != 'voice':
        return {'error': out.get('why', 'invalid response')}
    insult = out.get('insult') and out['insult_conf'] >= .8 or out.get('harass') == 'clear'
    meme = out.get('meme') and out['meme_conf'] >= .75
    if out.get('meme_pending'):
        meme = client.post('/api/memes/pending', json={'t': out['meme_pending'], 'sid': sid}).json().get('meme')
    pred = 'hostile_abuse' if insult else 'deconstruct_meme' if meme else 'normal_chat'
    recognition = out.get('recognition', {})
    stage = out.get('stage_outcome') or {}
    return dict(pred=pred, usage=recognition.get('meme_usage'), acts=recognition.get('speech_acts'),
                intent=out.get('intent') or (out.get('beat') or {}).get('read', {}).get('intent'),
                harass=out.get('harass'), pending=bool(out.get('meme_pending')), why=out.get('why'),
                tier=stage.get('offence_tier'), mode=stage.get('omen_mode'), decision=stage.get('decision'))


def run_group(client, rows):
    sid = client.post('/api/session', json={}).json()['sid']
    for row in rows:
        try:
            result = play(client, sid, row)
        except Exception as exc:
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            result = {'error': type(exc).__name__, 'location': f'{Path(frame.filename).name}:{frame.lineno}'}
            if type(exc).__name__ == 'ValidationError':
                result['validation'] = [exc.title, [(e['loc'],e['type']) for e in exc.errors()]]
        yield dict(id=row['id'], **result)


def archive(repo, revision, dest, *paths):
    dest.mkdir(exist_ok=True)
    with subprocess.Popen(['git', '-C', repo, 'archive', revision, *paths], stdout=subprocess.PIPE) as git:
        subprocess.run(['tar', '-x', '-C', dest], stdin=git.stdout, check=True)
    if git.returncode:
        raise RuntimeError(revision)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', choices=['a856f7b', 'candidate'], default='candidate')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--ids', nargs='+')
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['MOMO_STATE'] = tmp
        root = ROOT
        if args.revision == 'a856f7b':
            root = Path(tmp)
            archive(ROOT, '9795901', root, 'server')
            archive(HERE.parent, args.revision, root/'Mogents', 'mogents')
            archive(ROOT/'Monet', '6b29941', root/'Monet', 'monet')
            for name in ['tools', 'site', 'Motions', 'config']:
                (root/name).symlink_to(ROOT/name)
        sys.path.insert(0, str(root/'server'))
        import app
        app.stage_routes.get_manager()
        dest = args.output or HERE/'results'/f'{args.revision}.jsonl'
        dest.parent.mkdir(exist_ok=True)
        groups = {}
        for row in cases():
            if not args.ids or row['id'] in args.ids:
                groups.setdefault(row.get('session', row['id']), []).append(row)
        with TestClient(app.app) as client, ThreadPoolExecutor(max_workers=5) as pool, dest.open('w') as log:
            jobs = [pool.submit(list, run_group(client, rows)) for rows in groups.values()]
            for task in as_completed(jobs):
                for result in task.result():
                    print(json.dumps(result, ensure_ascii=False), file=log, flush=True)


if __name__ == '__main__':
    main()
