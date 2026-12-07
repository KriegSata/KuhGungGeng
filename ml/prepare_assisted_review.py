"""Plan, inspect and publish deduplicated, two-layer crab review packets.

Run plan -> review_assist_gpu -> inspect -> visual review -> publish. Originals,
human decisions and old PDFs are preserved. Duplicate deferral is not approval.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageOps

from ml.bulk_review import digest, render_cached_pdf, write_json
from ml.review_assist_gpu import fragment_union_candidates


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def defer_duplicates(rows, matches):
    """Keep stable identities and a reversible, unreviewed duplicate ledger."""
    selected, deferred = [], {}
    for row in rows:
        key = str(row['number'])
        match = matches.get(key)
        if not match or match.get('species_hint_conflict', True) or not match.get('metrics', {}).get('accepted'):
            selected.append(row)
            continue
        anchor = match['reference']
        chain = [row['number'], anchor]
        if anchor >= row['number']:
            raise ValueError('Duplicate references must point to earlier stable IDs')
        while (str(anchor) in matches and not matches[str(anchor)].get('species_hint_conflict', True)
               and matches[str(anchor)].get('metrics', {}).get('accepted')):
            parent = matches[str(anchor)]['reference']
            if parent >= anchor:
                raise ValueError('Invalid duplicate chain')
            anchor = parent
            chain.append(anchor)
        deferred[key] = dict(match, representative_review_id=f'EXP-{anchor:05}',
                             reference_chain=chain, status='deferred_visual_duplicate_unreviewed',
                             human_approval_inherited=False, training_ready=False)
    return selected, deferred


def plan(root, duplicates, output, start, end, replace_session=None):
    root, output = Path(root), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    state_path = root/'current-review-state.json'
    state = read(state_path)
    native = read(state['native_annotations'])
    annotations = defaultdict(list)
    for box in native['annotations']:
        annotations[box['image_id']].append(box)
    rows = []
    for image in native['images']:
        number = image['id']
        if not start <= number <= end:
            continue
        boxes = annotations[number]
        if any(a.get('attributes', {}).get('box_review_status') == 'reviewed' for a in boxes):
            raise ValueError(f'Cannot replace reviewed annotations: {number}')
        row = read(root/'records'/f'{image["asset_id"]}.json')
        row['boxes'] = [dict(bbox=a['bbox'], box_source=a.get('box_source', 'local_detector_draft'),
                             attributes=a.get('attributes', {})) for a in boxes]
        rows.append(row)
    rows.sort(key=lambda row: row['number'])
    scope = {row['review_id'] for row in rows}
    for pending in state['pending_review_packets']:
        session = read(pending['session'])
        if replace_session and Path(pending['session']).resolve() == Path(replace_session).resolve():
            if set(session['review_ids']) != scope or session['status'] != 'pending_human_review':
                raise ValueError('Replacement must match the entire existing pending session')
        elif scope.intersection(session['review_ids']):
            raise ValueError('Scope overlaps another pending review packet')
    result = read(duplicates)
    if not result.get('complete') or result['start'] > start or result['end'] < end:
        raise ValueError('Duplicate scan is incomplete for this scope')
    records = {}
    for path in (root/'records').glob('*.json'):
        record = read(path)
        records[record['number']] = record
    for number, match in result['matches'].items():
        if start <= int(number) <= end:
            for prefix, key in [('target', int(number)), ('reference', match['reference'])]:
                row = records[key]
                if digest(root/row['preview_file']) != match[f'{prefix}_preview_sha256']:
                    raise ValueError('Duplicate proof has a changed preview; rescreen first')
    active_images = {image['id'] for image in native['images']}
    active_matches = {key: value for key, value in result['matches'].items()
                      if int(key) in active_images and value['reference'] in active_images}
    selected, deferred = defer_duplicates(rows, active_matches)
    if not selected or len(selected) > 1000:
        raise ValueError('Select a scope yielding between 1 and 1000 displayed photos')
    value = dict(original_scope_review_ids=[r['review_id'] for r in rows],
                 review_ids=[r['review_id'] for r in selected], review_rows=selected,
                 deferred_duplicates=deferred, original_images=len(rows),
                 selected_images=len(selected), deferred_images=len(deferred),
                 human_approvals_added=0, source_duplicates_result=str(duplicates),
                 source_state_sha256=digest(state_path), replace_session=str(replace_session) if replace_session else None,
                 source_hashes={key: digest(Path(state[key])) for key in ['native_annotations', 'review_annotations', 'excluded_records']},
                 human_review_csv_sha256=digest(root/'human-review.csv'))
    write_json(output/'selection.json', value)
    return value


def inspect(root, selection, proposals, output):
    """Make inexpensive cached contact sheets; do not infer human approvals."""
    root, output, proposals = Path(root), Path(output), Path(proposals)
    selected = read(selection)
    blue = {}
    rows = selected['review_rows']
    for row in rows:
        draft = read(proposals/f'{row["review_id"]}.json')
        if draft['preview_sha256'] != row['preview_sha256']:
            raise ValueError('GPU draft preview changed')
        blue[str(row['number'])] = dict(boxes=fragment_union_candidates(draft['boxes']),
                                       original_blue_count=len(draft['boxes']),
                                       reference_fallback=draft['reference_fallback'], missing_blue=draft['missing_blue'])
    write_json(output/'blue-candidates.json', blue)
    write_json(output/'visual-review-queue.json', [row['number'] for row in rows])
    for start in range(0, len(rows), 16):
        sheet = Image.new('RGB', (2800, 1760), '#eeeeee')
        draw = ImageDraw.Draw(sheet)
        for j, row in enumerate(rows[start:start+16]):
            left, top = j % 4*700, j//4*440
            with Image.open(root/row['preview_file']) as image:
                image = ImageOps.contain(image.convert('RGB'), (690, 400))
            sheet.paste(image, (left, top+35))
            draw.text((left, top), row['review_id'], fill='black', font_size=28)
            for box in blue[str(row['number'])]['boxes']:
                x, y, w, h = box['bbox']
                sx, sy = image.width/row['width'], image.height/row['height']
                draw.rectangle([left+x*sx, top+35+y*sy, left+(x+w)*sx, top+35+(y+h)*sy], outline='blue', width=3)
        sheet.save(output/f'inspect-{start//16:02}.jpg')
        sheet.close()


def assisted_rows(selection, blue, manual):
    selected = selection['review_rows']
    if not {r['number'] for r in selected} <= set(manual.get('visually_checked', [])):
        raise ValueError('Inspect every blue contact-sheet photo before publishing')
    group_counts = Counter(d['representative_review_id'] for d in selection['deferred_duplicates'].values())
    rows = []
    for original in selected:
        row = deepcopy(original)
        number = row['number']
        key = str(number)
        row['reference_boxes'] = row['boxes']
        row['boxes'] = deepcopy(blue[key]['boxes'])
        if key in manual.get('boxes', {}):
            row['boxes'] = []
            for x, y, right, bottom in manual['boxes'][key]:
                if not (0 <= x < right <= 1 and 0 <= y < bottom <= 1):
                    raise ValueError(f'Invalid normalized manual draft: {key}')
                row['boxes'].append(dict(bbox=[x*row['width'], y*row['height'], (right-x)*row['width'], (bottom-y)*row['height']],
                                         box_source='assistant_visual_draft', attributes=dict(assist_method='assistant_visual_extent_draft')))
        flags = []
        hint = manual.get('species_hint_overrides', {}).get(key)
        if hint:
            row['folder_species_hint'] = original['species_hint']
            row['species_hint'] = hint
            row['species_hint_source'] = 'assistant_visual_suggestion'
            flags.append('ASSISTANT HINT: folder differs; verify species')
        for name, label in [('unresolved_crowds', 'CROWD: count unresolved; consider exclusion'),
                            ('crowd_completeness_review', 'CHECK EACH CRAB / COUNT'),
                            ('part_or_molt_use_review', 'SHELL/PART: training use pending'),
                            ('low_visibility_review', 'LOW VISIBILITY: verify presence'),
                            ('special_use_review', 'SPECIAL USE: composite/illustration/screen')]:
            if number in manual.get(name, []):
                flags.append(label)
        if blue[key]['reference_fallback'] and key not in manual.get('boxes', {}):
            flags.append('MODEL UNCONFIRMED: inspect blue extent')
        flags.extend(f for f in row['admission_flags'] if 'missing_proposal' not in f
                     and f not in {'missing_box_review', 'multiple_boxes_review'})
        row.update(admission_flags=list(dict.fromkeys(flags)), review_mode='assisted',
                   grouped_copies=group_counts[row['review_id']], training_ready=False)
        for box in row['boxes']:
            box.setdefault('attributes', {}).update(box_review_status='pending', species_review_status='unreviewed',
                                                    species_id='unknown', box_source=box['box_source'],
                                                    human_approval_inherited=False, assistant_visual_check=True)
            if hint:
                box['attributes'].update(species_hint=hint, folder_species_hint=original['species_hint'],
                                         species_hint_source='assistant_visual_suggestion')
        rows.append(row)
    return rows


def replace_annotations(coco, rows, *, preview=False):
    """Only replace displayed unreviewed geometry; reference boxes stay separate."""
    result = deepcopy(coco)
    selected = {row['number'] for row in rows}
    for box in result['annotations']:
        if box['image_id'] in selected and box.get('attributes', {}).get('box_review_status') == 'reviewed':
            raise ValueError('Cannot overwrite a human-approved box')
    next_id = max((a['id'] for a in result['annotations']), default=0)+1
    result['annotations'] = [a for a in result['annotations'] if a['image_id'] not in selected]
    for row in rows:
        sx = row['preview_width']/row['width'] if preview else 1
        sy = row['preview_height']/row['height'] if preview else 1
        for box in row['boxes']:
            x, y, w, h = box['bbox']
            result['annotations'].append(dict(id=next_id, image_id=row['number'], category_id=1,
                                              bbox=[x*sx, y*sy, w*sx, h*sy], area=w*h*sx*sy,
                                              segmentation=[], iscrowd=0, box_source=box['box_source'],
                                              attributes=deepcopy(box['attributes'])))
            next_id += 1
    return result


def replace_pending(pending, replacement, new_packet):
    result = deepcopy(pending)
    if replacement:
        matches = [j for j, item in enumerate(result) if Path(item['session']).resolve() == Path(replacement).resolve()]
        if len(matches) != 1:
            raise ValueError('Expected exactly one pending packet to replace')
        result[matches[0]] = new_packet
    else:
        result.append(new_packet)
    return result


def merge_duplicate_registry(prior, scan, groups, review_ids):
    """Publishing another packet must retain earlier duplicate deferrals."""
    registry = deepcopy(prior)
    paths = registry.get('group_records', [])
    if registry.get('groups'):
        paths = paths + [registry['groups']]
    registry.update(duplicate_scan=scan, groups=groups,
                    group_records=list(dict.fromkeys(paths + [groups])),
                    deferred_duplicate_review_ids=sorted(set(
                        registry.get('deferred_duplicate_review_ids', []) + review_ids)),
                    training_ready=False)
    return registry


def publish(root, selection_path, blue_path, manual_path, output, pdf):
    root, output, pdf = Path(root), Path(output), Path(pdf)
    selection = read(selection_path)
    state_path = root/'current-review-state.json'
    if digest(state_path) != selection['source_state_sha256']:
        raise ValueError('Review state changed since planning; replan before publishing')
    state = read(state_path)
    before = {key: digest(Path(state[key])) for key in ['native_annotations', 'review_annotations', 'excluded_records']}
    if before != selection['source_hashes'] or digest(root/'human-review.csv') != selection['human_review_csv_sha256']:
        raise ValueError('Source annotations or decisions changed')
    rows = assisted_rows(selection, read(blue_path), read(manual_path))
    for row in rows:
        if digest(root/row['preview_file']) != row['preview_sha256']:
            raise ValueError('Review preview checksum mismatch')
    write_json(output/'prior-state.json', state)
    write_json(output/'packet-records.json', rows)
    write_json(output/'duplicate-groups.json', selection['deferred_duplicates'])
    write_json(output/'orange-reference-boxes.json', {r['review_id']: r['reference_boxes'] for r in rows})
    native = replace_annotations(read(state['native_annotations']), rows)
    preview = replace_annotations(read(state['review_annotations']), rows, preview=True)
    write_json(output/'draft-coco-native.json', native)
    write_json(output/'draft-coco-review.json', preview)
    sys.path.insert(0, str(Path('data/curation/pdf-repair-tools').resolve()))
    import pymupdf as fitz
    chunks = []
    document = fitz.open()
    for start in range(0, len(rows), 120):
        path = output/f'assisted-chunk-{start//120+1:02}.pdf'
        render_cached_pdf(rows[start:start+120], root, path)
        with fitz.open(path) as source:
            for page in source:
                image = source.extract_image(page.get_images(full=True)[0][0])
                new = document.new_page(width=page.rect.width, height=page.rect.height)
                new.insert_image(new.rect, stream=image['image'])
        chunks.append(str(path))
    if pdf.exists():
        raise ValueError('Use a new public PDF filename; shared packets are immutable')
    document.set_metadata({'title': f'Crab assisted review: {len(rows)} representative photos',
                           'subject': 'Review BLUE A/B boxes and species hints; ORANGE R labels are references only'})
    document.save(pdf, garbage=4, deflate=True)
    document.close()
    with fitz.open(pdf) as final:
        if final.is_repaired or len(final) != (len(rows)+5)//6:
            raise ValueError('Invalid PDF structure or page count')
        index = 0
        for path in chunks:
            with fitz.open(path) as source:
                for page in source:
                    a, b = page.get_pixmap(matrix=fitz.Matrix(.3, .3)), final[index].get_pixmap(matrix=fitz.Matrix(.3, .3))
                    if (a.width, a.height, a.samples) != (b.width, b.height, b.samples):
                        raise ValueError(f'PDF page {index+1} differs from its source')
                    index += 1
        final[0].get_pixmap().save(str(output/'first-page.png'))
        pages = len(final)
    missing = [r['review_id'] for r in rows if not r['boxes']]
    session_path = pdf.with_suffix('.session.json')
    session = dict(status='pending_human_review', event_id=output.name, review_ids=selection['review_ids'],
                   photos=len(rows), pages=pages, pdf_sha256=digest(pdf),
                   native_annotations_sha256=digest(output/'draft-coco-native.json'),
                   original_scope_review_ids=selection['original_scope_review_ids'],
                   deferred_duplicate_review_ids=[f'EXP-{int(n):05}' for n in selection['deferred_duplicates']],
                   duplicate_groups=str(output/'duplicate-groups.json'), approval_layer='blue_boxes_only',
                   reference_layer_policy='Orange R labels are references, not additional objects or approval targets',
                   images_with_boxes=len(rows)-len(missing), unboxed_review_ids=missing,
                   species_hint_counts=dict(Counter(r['species_hint'] for r in rows)),
                   unmentioned_approval_policy_event='bulk-unmentioned-policy-approval-01', approved_images_added=0,
                   deferred_policy='No approval, rejection, species or training admission inherited by omitted copies',
                   unboxed_policy='Missing or unresolved crowds remain pending; never infer negatives or approve empty lists')
    write_json(session_path, session)
    summary = read(state['summary'])
    boxed = {a['image_id'] for a in native['annotations']}
    summary.update(candidate_images=len(native['images']), candidate_boxes=len(native['annotations']),
                   images_with_boxes=len(boxed), missing_box_cases=len(native['images'])-len(boxed),
                   packet_event_id=output.name, next_packet_images=len(rows), next_packet_review_ids=selection['review_ids'],
                   packet_images_with_boxes=len(rows)-len(missing), packet_missing_box_cases=len(missing),
                   unboxed_review_ids=missing, species_hint_counts=session['species_hint_counts'],
                   review_pdf=str(pdf), review_pdf_sha256=session['pdf_sha256'],
                   native_annotations_sha256=session['native_annotations_sha256'],
                   review_annotations_sha256=digest(output/'draft-coco-review.json'),
                   deferred_duplicate_images=len(selection['deferred_duplicates']),
                   new_assistant_draft_images=len(rows)-len(missing), new_assistant_draft_boxes=sum(len(r['boxes']) for r in rows))
    write_json(output/'summary.json', summary)
    # Decisions outside this session and the human CSV remain byte-identical.
    replacement = selection.get('replace_session')
    other_hashes = {item['session']: digest(Path(item['session'])) for item in state['pending_review_packets']
                    if not replacement or Path(item['session']).resolve() != Path(replacement).resolve()}
    pending = replace_pending(state['pending_review_packets'], replacement,
                              dict(pdf=str(pdf), session=str(session_path), status='pending_human_review'))
    if replacement:
        old = read(replacement)
        write_json(output/'superseded-session.json', old)
        old.update(status='superseded', superseded_by=str(session_path), approvals_added_by_replacement=0)
        write_json(Path(replacement), old)
    scope = set(selection['original_scope_review_ids'])
    state['presence_review_required'] = [n for n in state.get('presence_review_required', []) if n not in scope]+missing
    manual = read(manual_path)
    for key, field in [('part_or_molt_use_review', 'part_or_molt_training_use_pending'),
                       ('special_use_review', 'special_training_use_pending'),
                       ('crowd_completeness_review', 'crowd_completeness_review')]:
        state[field] = sorted(set(state.get(field, [])+[f'EXP-{n:05}' for n in manual.get(key, [])]))
    state.update(current_revision=str(output), summary=str(output/'summary.json'),
                 native_annotations=str(output/'draft-coco-native.json'), review_annotations=str(output/'draft-coco-review.json'),
                 next_packet=str(pdf), next_packet_session=str(session_path), pending_review_packets=pending,
                 review_deduplication=merge_duplicate_registry(state.get('review_deduplication', {}),
                     selection['source_duplicates_result'], str(output/'duplicate-groups.json'),
                     session['deferred_duplicate_review_ids']))
    if before != {key: digest(Path(read(output/'prior-state.json')[key])) for key in before}:
        raise ValueError('Original annotation/decision files changed')
    if not all(digest(Path(path)) == sha for path, sha in other_hashes.items()):
        raise ValueError('Another pending session changed')
    if digest(root/'human-review.csv') != selection['human_review_csv_sha256']:
        raise ValueError('Unexpected human decision mutation')
    write_json(output/'verification.json', dict(status='passed', pages_pixel_compared=pages,
               previews_checksum_checked=len(rows), other_pending_sessions_preserved=other_hashes,
               source_hashes_preserved=before, human_review_csv_sha256=selection['human_review_csv_sha256'],
               human_approvals_added=0, duplicate_deferrals=len(selection['deferred_duplicates']),
               native_images_unchanged=True, original_photos_and_models_unchanged=True))
    # Publish the pointer after artifacts and verification are complete.
    write_json(state_path, state)
    return session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('plan')
    for arg in ['root', 'duplicates', 'output']: p.add_argument(arg, type=Path)
    p.add_argument('--start', type=int, required=True)
    p.add_argument('--end', type=int, required=True)
    p.add_argument('--replace-session', type=Path)
    p = sub.add_parser('inspect')
    for arg in ['root', 'selection', 'proposals', 'output']: p.add_argument(arg, type=Path)
    p = sub.add_parser('publish')
    for arg in ['root', 'selection_path', 'blue_path', 'manual_path', 'output', 'pdf']: p.add_argument(arg, type=Path)
    args = vars(parser.parse_args())
    command = args.pop('command')
    result = globals()[command](**args)
    if result: print(json.dumps({k: result[k] for k in ['selected_images', 'deferred_images'] if k in result}))


if __name__ == '__main__':
    main()
