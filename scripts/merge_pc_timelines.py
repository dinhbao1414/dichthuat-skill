"""Merge editable film timelines, never render. Explicit ordered source manifest only."""
import argparse
import copy
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
import uuid

SKILL = Path(__file__).resolve().parents[1]
PICTURE_TRACKS = {'01 · Z-Image scenes', 'Tranh theo cảnh'}


def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def write(p, value):
    Path(p).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def sha(p):
    with Path(p).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def walk(value):
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk(v)


def rewrite(value, mapping):
    if isinstance(value, str):
        if value in mapping:
            return mapping[value]
        if value.startswith(('{', '[')):
            try:
                parsed = json.loads(value)
            except ValueError:
                return value
            changed = rewrite(parsed, mapping)
            return value if changed == parsed else json.dumps(changed, ensure_ascii=False)
        return value
    if isinstance(value, list):
        return [rewrite(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: rewrite(v, mapping) for k, v in value.items()}
    return value


def local_paths(d, project=None):
    found = set()
    def scan(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in ('path', 'font_path', 'file_Path') and isinstance(x, str) and x:
                    if x.startswith(('http:', 'https:')):
                        raise ValueError('Nonlocal dependency: ' + x)
                    if ':/' in x or ':\\' in x:
                        if not Path(x).is_file():
                            raise FileNotFoundError(x)
                        found.add(x)
                    elif x.startswith('##_draftpath_placeholder_'):
                        match = re.fullmatch(r'##_draftpath_placeholder_[^/\\]+_##[/\\](.+)', x)
                        if project is None or match is None:
                            raise ValueError('Unsupported CapCut media placeholder: ' + x)
                        candidate = (project / match[1]).resolve()
                        if not candidate.is_relative_to(project) or not candidate.is_file():
                            raise FileNotFoundError(candidate)
                        found.add(x)
                if k == 'content' and isinstance(x, str):
                    try:
                        scan(json.loads(x))
                    except ValueError:
                        pass
                else:
                    scan(x)
        elif isinstance(v, list):
            for x in v:
                scan(x)
    scan(d)
    return found


def rank(track):
    name = track['name']
    names = ['01 · Z-Image scenes', '02 · Subtitle shade', 'SUB · JA', 'SUB · VI',
             'TITLE · JA', 'TITLE · VI', 'Fiction notice']
    if name in names:
        return names.index(name)
    illustrated = {'Tranh theo cảnh': 0, 'Nền phụ đề': 1, 'Phụ đề Nhật': 2,
                   'Phụ đề Việt': 3, 'Tên nhân vật': 4, 'Nhạc nền': 11}
    if name in illustrated:
        return illustrated[name]
    if name.startswith(('VOICE · ', 'Thoại · ')):
        return 10
    if name.startswith('MUSIC · '):
        return 11
    raise ValueError('Unrecognized nonempty track; preserve manually: ' + name)


def track_key(track):
    return json.dumps({k: v for k, v in track.items() if k not in ('id', 'segments')}, sort_keys=True)


def validate(d):
    ids = [m['id'] for rows in d['materials'].values() for m in rows if m.get('id')]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate material definitions')
    mids = set(ids)
    segids = set()
    pictures = []
    count = 0
    for tr in d['tracks']:
        for s in tr['segments']:
            count += 1
            if s['id'] in segids:
                raise ValueError('Duplicate segment ID')
            segids.add(s['id'])
            for ref in [s['material_id']] + s.get('extra_material_refs', []):
                if ref not in mids:
                    raise ValueError('Missing material reference: ' + ref)
            t = s['target_timerange']
            if t['start'] < 0 or t['duration'] <= 0 or t['start'] + t['duration'] > d['duration']:
                raise ValueError('Segment outside timeline')
            if tr['name'] in PICTURE_TRACKS:
                pictures.append(t)
    cursor = 0
    for t in sorted(pictures, key=lambda x: x['start']):
        if t['start'] != cursor:
            raise ValueError('Gap/overlap in picture coverage')
        cursor += t['duration']
    if cursor != d['duration']:
        raise ValueError('Incomplete picture coverage')
    paths = local_paths(d)
    return {'clips': count, 'shots': len(pictures), 'tracks': len(d['tracks']),
            'materials': len(mids), 'local_files': len(paths), 'duration_us': d['duration']}


def load_sources(manifest):
    result, episode_ids = [], set()
    for index, item in enumerate(manifest['sources']):
        p = Path(item['project']).resolve()
        d = read(p / 'draft_content.json')
        meta = read(p / 'draft_meta_info.json')
        mirrors = list((p / 'Timelines').glob('*/draft_content.json'))
        if len(mirrors) != 1 or read(mirrors[0]) != d:
            raise ValueError('Native/mirror disagreement: ' + str(p))
        placeholders = {x: (p / re.split(r'_##[/\\]', x, maxsplit=1)[1]).resolve().as_posix()
                        for x in local_paths(d, p) if x.startswith('##_draftpath_placeholder_')}
        if placeholders:
            d = rewrite(d, placeholders)
            meta = rewrite(meta, placeholders)
        for key in ('group_container', 'relationships', 'keyframe_graph_list', 'time_marks', 'lyrics_effects'):
            if d.get(key):
                raise ValueError('Unsupported advanced structure: ' + key)
        if any(d.get('keyframes', {}).values()):
            raise ValueError('External keyframe collections require explicit handling')
        if d['fps'] != 25 or (d['canvas_config']['width'], d['canvas_config']['height']) != (1920, 1080):
            raise ValueError('Mixed frame rate or canvas')
        for t in d['tracks']:
            if not t['segments']:
                continue
            rank(t)
            for s in t['segments']:
                if s.get('group_id') or s.get('keyframe_refs') or s.get('responsive_layout', {}) and s['responsive_layout'].get('enable'):
                    raise ValueError('Unsupported linked segment')
                if s.get('render_timerange') not in (None, {'start': 0, 'duration': 0}):
                    raise ValueError('Nonempty render timerange requires review')
        stats = validate(d)
        if item.get('kind') == 'master':
            if index != 0:
                raise ValueError('Existing master must be the first input')
            old = read(item['ledger'])
            if sha(p / 'draft_content.json') != old['native_content_sha256']:
                raise ValueError('Master changed: reconcile chapter offsets and ledger with current native edits first')
            chapters = copy.deepcopy(old['chapters'])
        else:
            chapters = [{'episode': item['episode'], 'source_project': str(p), 'duration_us': d['duration'], 'start_us': 0,
                         'review': item.get('review', [])}]
        for c in chapters:
            if c['episode'] in episode_ids:
                raise ValueError('Episode already included: ' + c['episode'])
            episode_ids.add(c['episode'])
        result.append({'item': item, 'path': p, 'content': d, 'meta': meta, 'chapters': chapters, 'stats': stats,
                       'hashes': {str(f): sha(f) for f in [p / 'draft_content.json', p / 'draft_meta_info.json', *mirrors]}})
    if not result:
        raise ValueError('No sources')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--deploy', action='store_true')
    a = parser.parse_args()
    manifest = read(a.manifest)
    out = Path(manifest['output']).resolve()
    name = manifest['name']
    if not name.strip() or name.endswith((' ', '.')) or any(c in name for c in '/\\:*?"<>|'):
        raise ValueError('Invalid master project name')
    if out.exists():
        raise FileExistsError('Choose a new master version: ' + str(out))
    sources = load_sources(manifest)
    print(json.dumps({'preflight': 'passed', 'sources': len(sources), 'seconds': sum(x['content']['duration'] for x in sources) / 1e6,
                      'clips': sum(x['stats']['clips'] for x in sources)}, ensure_ascii=False), flush=True)
    if a.check_only:
        return
    cfg = read(SKILL / 'windows-runtime.json')['capcut_pc']
    native = Path(cfg['draft_root']) / name
    if native.exists():
        raise FileExistsError('Choose a new master version: ' + str(native))
    endpoint = urllib.parse.urlsplit(cfg['api'])
    if endpoint.scheme != 'http' or endpoint.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('Loopback API required')
    out.mkdir(parents=True, exist_ok=False)
    write(out / 'master-input.json', manifest)
    events = []
    def call(method, payload):
        if method not in ('create_draft', 'save_draft'):
            raise ValueError('Only local draft container creation is permitted')
        request = urllib.request.Request(cfg['api'] + '/openapi/capcut-mate/v1/' + method,
                                         data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=120) as f:
            response = json.load(f)
        if response.get('code', 0) not in (0, 200):
            raise RuntimeError(response)
        events.append({'endpoint': method, 'response': response})
        write(out / 'api-calls.json', events)
        return response.get('data', response)
    url = call('create_draft', {'width': 1920, 'height': 1080})['draft_url']
    call('save_draft', {'draft_url': url})
    api_id = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['draft_id'][0]
    container = Path(cfg['upstream_dir']) / 'output/draft' / api_id
    master = copy.deepcopy(sources[0]['content'])
    master.update(id=str(uuid.uuid4()), name=name, duration=0, tracks=[], materials={k: [] for k in master['materials']})
    master['config']['export_range'] = None
    meta = read(container / 'draft_meta_info.json')
    meta['draft_id'] = str(uuid.uuid4())
    meta['draft_materials'] = []
    offset, groups, chapters, proof, filemap = 0, {}, [], [], {}
    meta_groups = {}
    asset_dir = out / 'assets'
    asset_dir.mkdir()
    for index, src in enumerate(sources):
        snap = out / 'sources' / ('%02d' % (index + 1))
        snap.mkdir(parents=True)
        write(snap / 'draft_content.json', src['content'])
        write(snap / 'draft_meta_info.json', src['meta'])
        identifiers = {v['id'] for root in (src['content'], src['meta']) for v in walk(root) if isinstance(v.get('id'), str) and v['id']}
        namespace = uuid.uuid4()
        mapping = {key: uuid.uuid5(namespace, key).hex for key in identifiers}
        for original in sorted(local_paths(src['content']) | local_paths(src['meta'])):
            if original not in filemap:
                digest = sha(original)
                dest = asset_dir / (digest + Path(original).suffix.lower())
                if not dest.exists():
                    shutil.copy2(original, dest)
                    if sha(dest) != digest:
                        raise ValueError('Asset copy hash mismatch')
                filemap[original] = {'path': dest.as_posix(), 'sha256': digest}
            mapping[original] = filemap[original]['path']
        d = rewrite(src['content'], mapping)
        m = rewrite(src['meta'], mapping)
        for cat, values in d['materials'].items():
            master['materials'].setdefault(cat, []).extend(values)
        for entry in m.get('draft_materials', []):
            header = {k: v for k, v in entry.items() if k != 'value'}
            mk = json.dumps(header, sort_keys=True)
            if mk not in meta_groups:
                meta_groups[mk] = {**header, 'value': []}
            meta_groups[mk]['value'].extend(entry.get('value', []))
        segment_proof = []
        for original_track, t in zip(src['content']['tracks'], d['tracks']):
            if not t['segments']:
                continue
            key = track_key(t)
            if key not in groups:
                groups[key] = {**t, 'id': uuid.uuid4().hex, 'segments': []}
            dest_track = groups[key]
            for before, s in zip(original_track['segments'], t['segments']):
                s['target_timerange']['start'] += offset
                dest_track['segments'].append(s)
                segment_proof.append({'source_id': before['id'], 'master_id': s['id'], 'track_key': key})
        for chapter in src['chapters']:
            chapter['start_us'] += offset
            chapter['end_us'] = chapter['start_us'] + chapter['duration_us']
            chapters.append(chapter)
        proof.append({'offset_us': offset, 'source_hashes': src['hashes'], 'mapping': mapping, 'segments': segment_proof})
        offset += d['duration']
        print('Merged', src['item']['episode'], 'end_seconds', offset / 1e6, flush=True)
    master['duration'] = offset
    meta['draft_materials'] = list(meta_groups.values())
    master['tracks'] = sorted(groups.values(), key=lambda t: (rank(t), t['name'], track_key(t)))
    for index, tr in enumerate(master['tracks']):
        tr['segments'].sort(key=lambda s: s['target_timerange']['start'])
        for s in tr['segments']:
            s['track_render_index'] = index
            s['render_index'] = index
    # Independent inverse check: everything except IDs, asset paths, absolute placement,
    # and the consistent global layer numbering must equal the native source exactly.
    actual = {s['id']: s for t in master['tracks'] for s in t['segments']}
    for src, pr in zip(sources, proof):
        for tr in src['content']['tracks']:
            for before in tr['segments']:
                expected = rewrite(before, pr['mapping'])
                expected['target_timerange']['start'] += pr['offset_us']
                got = copy.deepcopy(actual[expected['id']])
                for k in ('render_index', 'track_render_index'):
                    expected.pop(k, None)
                    got.pop(k, None)
                if got != expected:
                    raise ValueError('Native clip semantics changed: ' + before['id'])
    stats = validate(master)
    if stats['clips'] != sum(s['stats']['clips'] for s in sources):
        raise ValueError('Clip count changed')
    write(out / 'draft_content.json', master)
    write(out / 'draft_meta_info.json', meta)
    write(out / 'merge-proof.json', proof)
    write(out / 'asset-manifest.json', filemap)
    with (out / 'chapters.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['episode', 'start_seconds', 'end_seconds', 'duration_seconds'])
        writer.writeheader()
        for c in chapters:
            writer.writerow({'episode': c['episode'], 'start_seconds': c['start_us'] / 1e6,
                             'end_seconds': c['end_us'] / 1e6, 'duration_seconds': c['duration_us'] / 1e6})
    for pr in proof:
        for path, digest in pr['source_hashes'].items():
            if sha(path) != digest:
                raise ValueError('Source changed while merging; do not deploy: ' + path)
    report = {'status': 'structure_validated_ui_review_pending', 'mode': 'timeline_only', 'project_name': name,
              'episodes': len(chapters), **stats, 'clip_semantics_verified': True, 'assets_hash_verified': True,
              'ui_review': 'pending', 'listening_review': 'pending', 'rendered': False}
    if a.deploy:
        subprocess.run([cfg['deployer'], '--root', cfg['draft_root'], '--name', name, '--input', str(out)], check=True)
        deployed = read(native / 'draft_content.json')
        if deployed['tracks'] != master['tracks'] or deployed['materials'] != master['materials'] or deployed['duration'] != master['duration']:
            raise ValueError('Deployer changed timeline semantics')
        for mirror in (native / 'Timelines').glob('*/draft_content.json'):
            if read(mirror) != deployed:
                raise ValueError('Modern mirror mismatch')
        entries = read(native.parent / 'root_meta_info.json')['all_draft_store']
        if sum(Path(x.get('draft_fold_path', '')).resolve() == native for x in entries) != 1:
            raise ValueError('Missing or duplicate root index entry')
        report['pc_project'] = str(native)
        native_hash = sha(native / 'draft_content.json')
    else:
        native_hash = sha(out / 'draft_content.json')
    write(out / 'master-ledger.json', {'name': name, 'native_project': str(native) if a.deploy else None,
                                      'native_content_sha256': native_hash, 'chapters': chapters, 'duration_us': offset})
    write(out / 'timeline-qa.json', report)
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
