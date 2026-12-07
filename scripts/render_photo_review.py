"""Render numbered contact sheets of an existing review packet for chat."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def render(packet, output, batch_size=6, annotations=None, numbers=None, proposed=False):
    if output.exists():
        raise ValueError('Choose a new output directory to preserve review numbering')
    mapping = [json.loads(line) for line in (packet / 'image-mapping.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    coco = json.loads((annotations or packet / 'draft-coco.json').read_text(encoding='utf-8'))
    selected = [(i + 1, row) for i, row in enumerate(mapping)]
    if numbers is not None:
        if len(numbers) != len(set(numbers)) or not set(numbers) <= set(range(1, len(mapping) + 1)):
            raise ValueError('Review photo numbers must be unique entries in the packet')
        selected = [(number, mapping[number - 1]) for number in numbers]
    boxes = defaultdict(list)
    for box in coco['annotations']:
        boxes[box['image_id']].append(box)
    output.mkdir(parents=True)
    font_path = Path('C:/Windows/Fonts/arial.ttf')
    font = ImageFont.truetype(str(font_path), 26) if font_path.exists() else ImageFont.load_default(size=26)
    small = ImageFont.truetype(str(font_path), 19) if font_path.exists() else ImageFont.load_default(size=19)
    index = []
    color = '#17be78' if proposed else '#ff9c00'
    for start in range(0, len(selected), batch_size):
        group = selected[start:start + batch_size]
        sheet = Image.new('RGB', (1200, 60 + 490 * ((len(group) + 1) // 2)), '#f4f6f8')
        draw = ImageDraw.Draw(sheet)
        batch = start // batch_size + 1
        heading = ('Box corrections | ' + ', '.join(str(number) for number, _ in group) + ' | GREEN = PROPOSED') if proposed else f'Crab review: images {start + 1}-{start + len(group)} / {len(mapping)} | ORANGE = DRAFT'
        draw.text((18, 14), heading, font=font, fill='#17212b')
        for offset, (number, row) in enumerate(group):
            path = packet / 'images' / row['file_name']
            if hashlib.sha256(path.read_bytes()).hexdigest() != row['prepared_sha256']:
                raise ValueError('Packet checksum mismatch')
            with Image.open(path) as original:
                image = original.convert('RGB')
            resized = ImageOps.contain(image, (574, 418))
            x = (offset % 2) * 600 + 13 + (574 - resized.width) // 2
            y = 60 + (offset // 2) * 490 + 45 + (418 - resized.height) // 2
            sheet.paste(resized, (x, y))
            title_x, title_y = (offset % 2) * 600 + 14, 60 + (offset // 2) * 490
            items = boxes[row['image_id']]
            caption = 'proposed box(es)' if proposed else 'draft box(es)'
            draw.text((title_x, title_y), f'#{number} | {len(items)} {caption}', font=font, fill='#17212b')
            if row.get('species_hint'):
                draw.text((title_x, title_y + 27), 'Species hint: ' + row['species_hint'], font=small, fill='#17212b')
            references = []
            for j, box in enumerate(items):
                left, top, width, height = box['bbox']
                scale_x, scale_y = resized.width / image.width, resized.height / image.height
                bounds = [x + left * scale_x, y + top * scale_y,
                          x + (left + width) * scale_x, y + (top + height) * scale_y]
                draw.rectangle(bounds, outline=color, width=3)
                letter = chr(65 + j)
                text_box = draw.textbbox((0, 0), letter, font=small)
                label_x, label_y = bounds[0], max(y, bounds[1] - 23)
                draw.rectangle([label_x, label_y, label_x + text_box[2] + 8, label_y + 24], fill=color)
                draw.text((label_x + 4, label_y), letter, font=small, fill='#17212b')
                references.append(dict(letter=letter, annotation_id=box['id'], bbox=box['bbox']))
            index.append(dict(number=number, batch=batch, asset_id=row['asset_id'], source=row['source'],
                              prepared_sha256=row['prepared_sha256'], boxes=references, review_status='pending'))
        sheet.save(output / f'batch-{batch:02d}.jpg', quality=94)
    (output / 'review-index.json').write_text(json.dumps(index, indent=2), encoding='utf-8')
    print(f'Rendered {len(selected)} images in {(len(selected) + batch_size - 1) // batch_size} batches; no review decisions recorded.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--annotations', type=Path)
    parser.add_argument('--numbers', type=int, nargs='+')
    parser.add_argument('--proposed', action='store_true')
    args = parser.parse_args()
    render(args.packet, args.output, annotations=args.annotations, numbers=args.numbers, proposed=args.proposed)
