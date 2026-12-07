"""Audit folder-label hints and cross-dataset overlap without admitting training data."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path, PurePosixPath


def load_rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def audit(inventory_dir, folder_map, reference_paths=()):
    manifest = inventory_dir / 'inventory.jsonl'
    summary = json.loads((inventory_dir / 'summary.json').read_text(encoding='utf-8'))
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    if digest != summary['manifest_sha256']:
        raise ValueError('Inventory checksum mismatch')
    source_rows = load_rows(manifest)
    references, reference_info = [], []
    for path in reference_paths:
        records = load_rows(path)
        references.extend((path.as_posix(), r) for r in records)
        reference_info.append(dict(path=path.as_posix(), rows=len(records),
                                   sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    indexes = {key: defaultdict(list) for key in ('sha256', 'canonical_rgb_sha256')}
    perceptual = []
    for path, record in references:
        ref = dict(manifest=path, asset_id=record.get('asset_id'), source=record.get('source'),
                   split=record.get('split', 'unspecified'),
                   frozen_leakage_group=record.get('frozen_leakage_group'))
        for key, index in indexes.items():
            if record.get(key):
                index[record[key]].append(ref)
        if record.get('perceptual_hash') and record.get('validation_status', 'valid') == 'valid':
            perceptual.append((int(record['perceptual_hash'], 16), ref))
    rows = []
    for row in source_rows:
        parts = PurePosixPath(row['source']).parts
        folder = parts[0].strip() if len(parts) > 1 else '.'
        if folder not in folder_map:
            raise ValueError(f'Unmapped species folder: {folder}')
        config = folder_map[folder]
        expected = config.get('expected_filename_prefix')
        filename = PurePosixPath(row['source']).name
        # An explicit different scientific-name prefix is evidence of conflict;
        # screenshots/numeric names supply no species evidence either way.
        parts = filename.split('_')
        taxon_prefix = '_'.join(parts[:2]) if len(parts) >= 3 and all(p.isalpha() for p in parts[:2]) else None
        issues = []
        if taxon_prefix and expected and taxon_prefix.lower() != expected.lower():
            issues.append('filename_taxon_conflicts_with_folder_hint')
        if config.get('review_hold'):
            issues.append('folder_species_review_required')
        if row['validation_status'] != 'valid':
            issues.append('image_decode_failed')
        matches = {key: indexes[key].get(row.get(key), []) for key in indexes}
        near = []
        if row.get('perceptual_hash') and row['validation_status'] == 'valid':
            value = int(row['perceptual_hash'], 16)
            near = [dict(ref, hamming_distance=distance) for other, ref in perceptual
                    if (distance := (value ^ other).bit_count()) <= 4]
        rows.append(dict(asset_id=row['asset_id'], source=row['source'], sha256=row['sha256'],
                         folder=folder, species_hint=config['species_id'], species_id=None,
                         filename_taxon_hint=taxon_prefix, verification_status='unreviewed',
                         training_rights=None, split='unassigned', issues=issues,
                         reference_matches=matches, near_duplicate_reference_candidates=near))
    by_id = {r['asset_id']: r for r in rows}
    conflicts = {}
    for key in ('exact_duplicate_groups', 'canonical_duplicate_groups', 'near_duplicate_candidate_groups'):
        conflicts[key] = [group for group in summary[key]
                          if len({by_id[asset]['species_hint'] for asset in group}) > 1]
        for group in conflicts[key]:
            for asset in group:
                by_id[asset]['issues'].append('cross_species_' + key)
    report = dict(schema_version='shellfie.folder-audit.v1', source_root=summary['source_root'],
                  inventory_sha256=digest, images=len(rows), valid_images=summary['valid_images'],
                  unique_file_hashes=summary['unique_file_hashes'],
                  unique_decoded_images=summary['unique_decoded_images'],
                  duplicate_group_counts={key: len(summary[key]) for key in conflicts},
                  provisional_species_counts=dict(Counter(r['species_hint'] for r in rows)),
                  issue_counts=dict(Counter(issue for r in rows for issue in set(r['issues']))),
                  cross_species_duplicate_groups=conflicts,
                  reference_matched_images={key: sum(bool(r['reference_matches'][key]) for r in rows)
                                            for key in indexes},
                  near_reference_candidate_images=sum(bool(r['near_duplicate_reference_candidates']) for r in rows),
                  reference_manifests=reference_info,
                  splits_assigned=False, training_ready=False, approved_for_release=False,
                  limitations=['Folder and filename labels are hints, not reviewed species identities',
                               'Near matches require review; no split assignment is inferred from them',
                               'Exact/canonical matches to frozen data must preserve its connected split',
                               'No source/creator/capture groups, rights or original splits inferred',
                               'Old model training exposure is unknown without its original split manifest'])
    return rows, report


def write_audit(inventory_dir, mapping_path, output, reference_paths=()):
    if output.exists():
        raise ValueError('Output exists; choose a new version')
    folder_map = json.loads(mapping_path.read_text(encoding='utf-8'))
    rows, report = audit(inventory_dir, folder_map, reference_paths)
    report['folder_map_sha256'] = hashlib.sha256(mapping_path.read_bytes()).hexdigest()
    output.mkdir(parents=True)
    manifest = output / 'audit.jsonl'
    manifest.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    report['audit_manifest_sha256'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    (output / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    with (output / 'review-priorities.csv').open('w', newline='', encoding='utf-8') as file:
        writer = csv.DictWriter(file, fieldnames=['asset_id', 'source', 'species_hint',
                                                  'filename_taxon_hint', 'issues', 'reviewed_species_id', 'reviewer'])
        writer.writeheader()
        for row in rows:
            if row['issues']:
                writer.writerow({**{key: row[key] for key in ('asset_id', 'source', 'species_hint', 'filename_taxon_hint')},
                                 'issues': ';'.join(sorted(set(row['issues'])))})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('folder_map', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--reference', type=Path, action='append', default=[])
    args = parser.parse_args()
    print(json.dumps(write_audit(args.inventory, args.folder_map, args.output, args.reference), indent=2))


if __name__ == '__main__':
    main()
