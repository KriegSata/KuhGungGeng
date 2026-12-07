"""Reversible visual-duplicate screening and geometry transfer for human review.

Hashes retrieve candidates; only registered pixel agreement can defer a photo.
Nothing here grants a species label, annotation approval, split, or training use.
"""
import argparse
from collections import OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ml.bulk_review import digest, write_json

VERSION = 'review-assist-v1'


def variant(image, rotation=0, mirror=False, crop=1.0):
    h, w = image.shape[:2]
    margin = (1.0 - crop) / 2
    x, y = round(w * margin), round(h * margin)
    image = image[y:h-y or h, x:w-x or w]
    matrix = np.array([[1/crop, 0, -margin/crop],
                       [0, 1/crop, -margin/crop], [0, 0, 1.]], dtype=float)
    if mirror:
        image = image[:, ::-1]
        matrix = np.array([[-1., 0, 1], [0, 1, 0], [0, 0, 1]]) @ matrix
    turn = np.array([[0., 1, 0], [-1, 0, 1], [0, 0, 1]])
    for _ in range(rotation):
        matrix = turn @ matrix
    return np.ascontiguousarray(np.rot90(image, rotation)), matrix


def phash(image):
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA)
    low = cv2.dct(small.astype(np.float32))[:8, :8].reshape(-1)
    bits = low > np.median(low[1:])
    bits[0] = False
    return f'{int.from_bytes(np.packbits(bits).tobytes(), "big"):016x}'


def photo_features(root, row):
    path = root / row['preview_file']
    if digest(path) != row['preview_sha256']:
        raise ValueError(f'Changed preview: {row["review_id"]}')
    with Image.open(path) as source:
        image = np.asarray(source.convert('RGB'))
    hashes = []
    for crop in (1.0, .9, .8):
        for mirror in (False, True):
            for rotation in range(4):
                view, _ = variant(image, rotation, mirror, crop)
                hashes.append(dict(hash=phash(view), rotation=rotation,
                                   mirror=mirror, crop=crop))
    return dict(number=row['number'], preview_sha256=row['preview_sha256'], hashes=hashes)


def pixel_agreement(a, b, valid=None):
    a = cv2.resize(a, (256, 256), interpolation=cv2.INTER_AREA).astype(np.float32)/255
    b = cv2.resize(b, (256, 256), interpolation=cv2.INTER_AREA).astype(np.float32)/255
    ga, gb = a.mean(axis=2), b.mean(axis=2)
    ea = cv2.Sobel(ga, cv2.CV_32F, 1, 0) ** 2 + cv2.Sobel(ga, cv2.CV_32F, 0, 1) ** 2
    eb = cv2.Sobel(gb, cv2.CV_32F, 1, 0) ** 2 + cv2.Sobel(gb, cv2.CV_32F, 0, 1) ** 2
    mask = np.ones(ga.shape, bool) if valid is None else cv2.resize(valid.astype('uint8'), (256,256), interpolation=cv2.INTER_NEAREST).astype(bool)
    texture = mask & ((ea > .025) | (eb > .025))
    if texture.sum() < 200 or min(ga[mask].std(), gb[mask].std()) < .025:
        return dict(accepted=False, reason='insufficient_texture')
    error = np.abs(a-b).mean(axis=2)
    correlation = float(np.corrcoef(ga[mask], gb[mask])[0,1])
    edge_correlation = float(np.corrcoef(ea[mask], eb[mask])[0,1])
    mae = float(error[mask].mean())
    texture_mae = float(error[texture].mean())
    accepted = mae <= .025 and texture_mae <= .065 and correlation >= .985 and edge_correlation >= .87
    return dict(accepted=bool(accepted), mae=mae, texture_mae=texture_mae,
                correlation=correlation, edge_correlation=edge_correlation)


class PhotoCache:
    def __init__(self, root, rows, size=64):
        self.root, self.rows, self.size = root, rows, size
        self.cache = OrderedDict()

    def get(self, number):
        if number not in self.cache:
            with Image.open(self.root / self.rows[number]['preview_file']) as source:
                image = source.convert('RGB')
                image.thumbnail((800,800))
                self.cache[number] = np.asarray(image)
            if len(self.cache) > self.size:
                self.cache.popitem(last=False)
        self.cache.move_to_end(number)
        return self.cache[number]


def register_pair(query, reference, qspec, rspec, *, allow_registration=True):
    qv, qt = variant(query, qspec['rotation'], qspec['mirror'], qspec['crop'])
    rv, rt = variant(reference, rspec['rotation'], rspec['mirror'], rspec['crop'])
    aspect_error = abs(np.log((qv.shape[1]/qv.shape[0])/(rv.shape[1]/rv.shape[0])))
    metrics = pixel_agreement(qv, rv)
    if qspec['crop'] == 1.0 and aspect_error <= .025 and metrics['accepted']:
        return dict(method='dihedral_pixel_match', target_to_reference=(np.linalg.inv(rt) @ qt).tolist(), metrics=metrics)
    if not allow_registration:
        return None
    # ORB only proposes a registration. Strong pixel agreement is still mandatory.
    qg, rg = cv2.cvtColor(qv, cv2.COLOR_RGB2GRAY), cv2.cvtColor(rv, cv2.COLOR_RGB2GRAY)
    orb = cv2.ORB_create(nfeatures=1800)
    qk, qd = orb.detectAndCompute(qg, None); rk, rd = orb.detectAndCompute(rg, None)
    if qd is None or rd is None:
        return None
    matches = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(qd, rd, k=2)
    good = [pair[0] for pair in matches if len(pair)==2 and pair[0].distance < .72*pair[1].distance]
    if len(good) < 28:
        return None
    qp = np.float32([qk[m.queryIdx].pt for m in good]); rp = np.float32([rk[m.trainIdx].pt for m in good])
    homography, inliers = cv2.findHomography(qp, rp, cv2.RANSAC, 2.0)
    if homography is None or int(inliers.sum()) < 25 or inliers.mean() < .85:
        return None
    qscale = np.diag([qv.shape[1], qv.shape[0], 1.])
    rscale = np.diag([rv.shape[1], rv.shape[0], 1.])
    normalized = np.linalg.inv(rscale) @ homography @ qscale
    normalized /= normalized[2,2]
    if np.abs(normalized[2,:2]).max() > .025:
        return None  # different viewpoints are not interchangeable review photos
    grid = set((min(3,int(x/qv.shape[1]*4)),min(3,int(y/qv.shape[0]*4))) for x,y in qp[inliers.ravel().astype(bool)])
    if len(grid) < 6:
        return None
    inverse = np.linalg.inv(homography)
    warped = cv2.warpPerspective(rv, inverse, (qv.shape[1],qv.shape[0]))
    valid = cv2.warpPerspective(np.ones(rv.shape[:2],dtype='uint8'), inverse, (qv.shape[1],qv.shape[0]))
    if valid.mean() < .97:
        return None  # a small earlier crop cannot replace a wider new view
    metrics = pixel_agreement(qv, warped, valid)
    if not metrics['accepted']:
        return None
    return dict(method='orb_registered_pixel_match', target_to_reference=(np.linalg.inv(rt) @ normalized @ qt).tolist(),
                metrics=dict(metrics, inliers=int(inliers.sum()), inlier_ratio=float(inliers.mean()), target_coverage=float(valid.mean())))


def transfer_boxes(boxes, reference_size, target_size, target_to_reference):
    """Transform reviewed geometry into an explicitly unreviewed target draft."""
    inverse = np.linalg.inv(np.asarray(target_to_reference, dtype=float))
    rw,rh = reference_size; tw,th = target_size
    output = []
    for box in boxes:
        x,y,w,h = box['bbox']
        points = np.array([[x/rw,y/rh,1],[(x+w)/rw,y/rh,1],[(x+w)/rw,(y+h)/rh,1],[x/rw,(y+h)/rh,1.]])
        mapped = points @ inverse.T; mapped = mapped[:,:2]/mapped[:,2,None]
        lo,hi = np.maximum(0,mapped.min(axis=0)),np.minimum(1,mapped.max(axis=0))
        if np.any(hi-lo <= 0):
            continue
        output.append(dict(bbox=[float(lo[0]*tw),float(lo[1]*th),float((hi[0]-lo[0])*tw),float((hi[1]-lo[1])*th)],
                           box_source='assistant_assisted_draft', attributes=dict(box_review_status='pending',species_id='unknown',species_review_status='unreviewed',assist_method='registered_geometry_transfer',source_annotation_id=box.get('id'),human_approval_inherited=False)))
    return output


def scan(root, cache_dir, start, end, *, workers=4):
    """Screen current/upcoming views against all earlier stable IDs, without deletion."""
    cv2.setNumThreads(1)
    root, cache_dir = Path(root),Path(cache_dir); cache_dir.mkdir(parents=True,exist_ok=True)
    records = sorted((json.loads(p.read_text(encoding='utf-8')) for p in (root/'records').glob('*.json')),key=lambda r:r['number'])
    rows = {row['number']:row for row in records}
    features_path=cache_dir/'features.json'
    cached=json.loads(features_path.read_text()) if features_path.exists() else {}
    missing=[row for row in records if str(row['number']) not in cached or cached[str(row['number'])]['preview_sha256'] != row['preview_sha256']]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i,result in enumerate(pool.map(lambda row:photo_features(root,row),missing),1):
            cached[str(result['number'])]=result
            if i%500==0:print(f'Fingerprinted {i}/{len(missing)} uncached previews',flush=True)
    write_json(features_path,cached)
    index=defaultdict(list)
    for number,feat in cached.items():
        for spec in feat['hashes']:
            code=int(spec['hash'],16)
            for band in range(8):index[(band,(code>>(band*8))&255)].append((int(number),code,spec))
    photos=PhotoCache(root,rows); result_path=cache_dir/f'duplicates-{start:05}-{end:05}.json'
    results=json.loads(result_path.read_text()) if result_path.exists() else dict(version=VERSION,start=start,end=end,matches={},candidates={},complete=False)
    if results.get('version')!=VERSION:raise ValueError('Use a new cache for changed algorithms')
    for number in range(start,end+1):
        key=str(number)
        if key in results['matches'] or key in results['candidates']:continue
        choices={}
        for qs in cached[key]['hashes']:
            if qs['crop']!=1.0:continue
            qcode=int(qs['hash'],16)
            for band in range(8):
                bucket=index[(band,(qcode>>(band*8))&255)]
                if len(bucket)>2500:continue
                for ref,code,rs in bucket:
                    if ref>=number:continue
                    distance=(qcode^code).bit_count()
                    if distance>8:continue
                    if ref not in choices or distance<choices[ref][0]:choices[ref]=(distance,qs,rs)
        ordered=sorted(choices,key=lambda ref:(choices[ref][0],ref))[:30]
        results['candidates'][key]=[dict(reference=ref,distance=choices[ref][0]) for ref in ordered]
        for ref in ordered:
            distance,qs,rs=choices[ref]
            match=register_pair(photos.get(number),photos.get(ref),qs,rs,allow_registration=distance<=5)
            if match:
                match.update(target=number,reference=ref,phash_distance=distance,target_preview_sha256=rows[number]['preview_sha256'],reference_preview_sha256=rows[ref]['preview_sha256'],species_hint_conflict=rows[number]['species_hint']!=rows[ref]['species_hint'])
                results['matches'][key]=match;break
        if (number-start+1)%50==0:
            write_json(result_path,results);print(f'Screened {number-start+1}/{end-start+1}; verified matches={len(results["matches"])}',flush=True)
    results['complete']=True;write_json(result_path,results)
    print(json.dumps(dict(result=str(result_path),verified_matches=len(results['matches']),screened=len(results['candidates']))),flush=True)
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('root',type=Path);parser.add_argument('cache',type=Path);parser.add_argument('--start',type=int,required=True);parser.add_argument('--end',type=int,required=True);parser.add_argument('--workers',type=int,default=4)
    args=parser.parse_args();scan(args.root,args.cache,args.start,args.end,workers=args.workers)


if __name__=='__main__':main()
