"""Join inventory, source evidence and user permission into an unreviewed collection."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re

from .audit_folder_dataset import load_rows


def open_license(value):
    value = (value or '').lower().rstrip('/')
    return value in {'cc0', 'cc-by', 'cc-by-sa'} or bool(re.fullmatch(
        r'https?://creativecommons.org/(licenses/(by|by-sa)/[0-9.]+(/legalcode)?|publicdomain/zero/[0-9.]+)', value))


def assemble(inventory_dir, audit_dir, permission_path, output, per_class=12):
    if output.exists():
        raise ValueError('Output exists; choose a new collection version')
    if per_class < 1:
        raise ValueError('Review batch size must be positive')
    manifest = inventory_dir / 'inventory.jsonl'
    inventory_summary = json.loads((inventory_dir / 'summary.json').read_text(encoding='utf-8'))
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    permission = json.loads(permission_path.read_text(encoding='utf-8'))
    if digest != inventory_summary['manifest_sha256'] or digest != permission['inventory_sha256']:
        raise ValueError('Inventory/permission checksum mismatch')
    if permission.get('training_rights') is not True or not permission.get('event_id'):
        raise ValueError('Explicit training permission evidence required')
    audit_summary = json.loads((audit_dir / 'summary.json').read_text(encoding='utf-8'))
    audit_manifest = audit_dir / 'audit.jsonl'
    if audit_summary['inventory_sha256'] != digest or hashlib.sha256(audit_manifest.read_bytes()).hexdigest() != audit_summary['audit_manifest_sha256']:
        raise ValueError('Audit checksum mismatch')
    hints = {r['asset_id']: r for r in load_rows(audit_manifest)}
    original_rows = load_rows(manifest)
    root = Path(inventory_summary['source_root']).resolve(strict=True)
    if output.resolve().is_relative_to(root):
        raise ValueError('Collection output must be outside originals')
    evidence, sidecars = defaultdict(list), []
    photo_manifest = root / 'sources.jsonl'
    if photo_manifest.exists():
        for row in load_rows(photo_manifest):
            evidence[row['sha256']].append(dict(kind='photo_source_manifest',
                source_url=row['photo_page_url'], observation_group=row['observation_group'],
                creator_group=row['creator_group'], creator=row.get('attribution'),
                license=row['license_code'], species_hint=row['species_hint'],
                sidecar=photo_manifest.name, photo_id=row['photo_id']))
        sidecars.append(photo_manifest)
    for log in sorted(root.rglob('collection_log.csv')):
        with log.open(encoding='utf-8-sig', newline='') as file:
            for row in csv.DictReader(file):
                if row.get('status') != 'downloaded' or not row.get('sha256'):
                    continue
                species = re.sub(r'[^a-z0-9]+', '-', row.get('species', '').lower()).strip('-')
                evidence[row['sha256']].append(dict(kind='collection_log',
                    source_url=row.get('page_url'), image_url=row.get('image_url'),
                    observation_group='gbif-occurrence-' + row['occurrence_key'] if row.get('occurrence_key') else None,
                    creator=row.get('creator'), license=row.get('license'), species_hint=species,
                    sidecar=log.relative_to(root).as_posix()))
        sidecars.append(log)
    groups = defaultdict(list)
    for row in original_rows:
        if row['validation_status'] == 'valid':
            groups[row['canonical_rgb_sha256']].append(row)
    records, selected = [], []
    for group in groups.values():
        row = group[0]
        labels = sorted({hints[r['asset_id']]['species_hint'] for r in group})
        sources = []
        for alias in group:
            sources.extend(dict(item, matched_source_sha256=alias['sha256']) for item in evidence.get(alias['sha256'], []))
        flags = sorted({issue for alias in group for issue in hints[alias['asset_id']]['issues']})
        if len(labels) != 1:
            flags.append('conflicting_duplicate_species_hints')
        if any(s.get('species_hint') and s['species_hint'] not in labels for s in sources):
            flags.append('source_species_hint_conflict')
        if any(not open_license(s.get('license')) for s in sources):
            flags.append('source_license_use_review')
        if min(row['width'], row['height']) < 128:
            flags.append('low_resolution')
        if not sources:
            flags.append('capture_group_not_recorded')
        record = dict(row, aliases=[dict(asset_id=r['asset_id'], source=r['source'], sha256=r['sha256']) for r in group],
                      species_hint=labels[0] if len(labels) == 1 else None, species_id=None,
                      verification_status='unreviewed', species_review_status='unreviewed',
                      source_evidence=sources, user_permission_event_id=permission['event_id'],
                      user_training_permission=True, provenance_event_id=permission['event_id'],
                      creator=sources[0].get('creator') if sources else 'user_in_chat',
                      license=sources[0].get('license') if sources else 'permission-on-file',
                      training_rights=None if 'source_license_use_review' in flags else True,
                      capture_session_id=None, split='unassigned', admission_flags=sorted(set(flags)),
                      training_ready=False, approved_for_release=False)
        records.append(record)
    records.sort(key=lambda r: (r['species_hint'] or '', r['sha256']))
    for number, row in enumerate(records, 1):
        row['review_id'] = f'EXP-{number:05d}'
    # Small first packet: each class includes flags and diverse near-duplicate groups.
    for species in sorted({r['species_hint'] for r in records if r['species_hint']}):
        candidates = [r for r in records if r['species_hint'] == species]
        flagged = [r for r in candidates if any(f != 'capture_group_not_recorded' for f in r['admission_flags'])]
        ordered = flagged[:2] + [r for r in candidates if r not in flagged[:2]]
        picked, seen = [], set()
        for row in ordered:
            group_id = row['near_duplicate_candidate_group']
            if group_id in seen:
                continue
            picked.append(row)
            seen.add(group_id)
            if len(picked) == per_class:
                break
        selected.extend(picked)
    output.mkdir(parents=True)
    collection = output / 'curation.jsonl'
    collection.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records), encoding='utf-8')
    fields = ['review_id', 'asset_id', 'source', 'sha256', 'species_hint', 'species_id',
              'crab_presence', 'review_status', 'reviewer', 'notes']
    with (output / 'species-review.csv').open('w', encoding='utf-8', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in records:
            writer.writerow({**{k: row[k] for k in fields if k in row}, 'review_status': 'unreviewed'})
    priority = output / 'priority-inventory'
    priority.mkdir()
    # Keep inventory semantics; hints never become approved species labels.
    chosen = [{**next(r for r in original_rows if r['asset_id'] == item['asset_id']),
               'species_hint': item['species_hint'], 'review_id': item['review_id']} for item in selected]
    priority_manifest = priority / 'inventory.jsonl'
    priority_manifest.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in chosen), encoding='utf-8')
    (priority / 'summary.json').write_text(json.dumps(dict(source_root=str(root), images=len(chosen),
        manifest_sha256=hashlib.sha256(priority_manifest.read_bytes()).hexdigest()), indent=2), encoding='utf-8')
    report = dict(schema_version='shellfie.curation-plan.v1', inventory_sha256=digest,
        source_files=len(original_rows), unique_decoded_images=len(records),
        duplicate_aliases_not_repeated=len(original_rows)-len(records),
        provisional_species_counts=dict(Counter(r['species_hint'] for r in records)),
        user_training_permission_recorded=True, permission_event_id=permission['event_id'],
        source_documented_unique_images=sum(bool(r['source_evidence']) for r in records),
        flag_counts=dict(Counter(f for r in records for f in r['admission_flags'])),
        source_sidecars=[dict(path=str(p), sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sidecars],
        selected_first_review_images=len(chosen), selected_species_counts=dict(Counter(r['species_hint'] for r in chosen)),
        collection_sha256=hashlib.sha256(collection.read_bytes()).hexdigest(),
        reviewed_images=0, splits_assigned=False, training_ready=False, approved_for_release=False,
        limitations=['Source/folder labels remain hints; no human/expert species or box approval inferred',
                    'Structured source attributions/licenses retained alongside user permission',
                    'Related observations/creators/near-duplicate candidates need grouping review',
                    'First review packet is a subset; it does not approve the rest of the collection',
                    'No independent baseline, Cleanlab predictions, training or model promotion performed'])
    (output / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('audit', type=Path)
    parser.add_argument('permission', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--per-class', type=int, default=12)
    args = parser.parse_args()
    print(json.dumps(assemble(args.inventory, args.audit, args.permission, args.output, args.per_class), indent=2))
