"""Local alpha cutout of the exact user image; no synthesis or RGB editing.

Run with the project's Python/Pillow environment. The original is copied byte
for byte. Only an antialiased contour alpha mask and lossless crop are applied.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw

SOURCE_DEFAULT = Path(r"C:/Users/abc/AppData/Local/Temp/codex-clipboard-b24a7c33-3f20-487c-8e20-f456a760e09f.png")
CROP = (66, 55, 343, 265)
SUPERSAMPLE = 8
# Original 400x300 pixel coordinates, clockwise. Includes the LiDAR cap,
# platform, both mirrors, body and visible tires; excludes floor reflections.
CONTOUR = [
    (216, 57), (219, 56.5), (230, 56.5), (233, 58), (234, 66.5),
    (237, 68.5), (240, 72), (242, 74.5), (252, 74), (262, 76),
    (267, 77), (276, 78), (286, 80), (295, 83), (300, 84),
    (307, 83.5), (309, 85), (310, 90), (319, 93), (327, 96),
    (333, 99), (335, 102), (337, 107), (337.5, 112), (339, 116),
    (339.5, 122), (338.5, 128), (338, 136), (337, 142), (336, 145),
    (335, 149), (334.5, 157), (332.5, 165), (330, 171), (326, 176.5),
    (322, 180.5), (317, 183), (312, 183.5), (308, 182), (304.5, 179.5),
    (293, 186), (280, 193.5), (267, 201), (253, 209), (238, 217.5),
    (227, 224), (223.5, 233), (220, 242), (215.5, 250), (210, 256),
    (205, 259.5), (200, 261.5), (194.5, 261.5), (188, 259.5),
    (182, 256.5), (177.5, 252.5), (171, 253), (160, 251), (147, 248),
    (133, 243.5), (118, 238), (104, 232), (92, 226), (82, 219),
    (75, 212), (71, 205), (68.5, 196), (67, 185), (68, 177),
    (70, 171), (75, 166), (82, 160), (78, 161.5), (74, 163),
    (72, 161), (71, 156), (71.5, 150), (73, 146.5), (79, 144),
    (87, 141), (94, 139), (94, 136), (94.5, 133.5), (98, 133),
    (103, 133.5), (106, 136), (107, 139), (114, 137.5), (121, 135.5),
    (130, 128), (141, 119), (151, 110), (161, 103), (171, 97),
    (178, 94), (178, 88), (180, 84.5), (187, 81.5), (196, 78.5),
    (205, 76), (208, 74.5), (209, 71), (211, 69), (215, 67.5),
]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=SOURCE_DEFAULT)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[1] / 'public/images')
    args = parser.parse_args()
    source_bytes = args.source.read_bytes()
    with Image.open(args.source) as source:
        if source.size != (400, 300):
            raise ValueError('The traced user original must remain exactly 400x300')
        original_rgb = source.convert('RGB')
    high = Image.new('L', (400 * SUPERSAMPLE, 300 * SUPERSAMPLE), 0)
    ImageDraw.Draw(high).polygon([(round(x * SUPERSAMPLE), round(y * SUPERSAMPLE)) for x, y in CONTOUR], fill=255)
    alpha = high.resize((400, 300), Image.Resampling.LANCZOS)
    output = original_rgb.crop(CROP).convert('RGBA')
    output.putalpha(alpha.crop(CROP))
    # Verify that adding alpha/cropping did not touch any source RGB pixel.
    if output.convert('RGB').tobytes() != original_rgb.crop(CROP).tobytes():
        raise AssertionError('RGB provenance check failed')
    args.output.mkdir(parents=True, exist_ok=True)
    original_path = args.output / 'ego-reference-original.png'
    cutout_path = args.output / 'ego-reference-cutout.png'
    original_path.write_bytes(source_bytes)
    output.save(cutout_path, format='PNG')
    histogram = output.getchannel('A').histogram()
    metadata = {
        'type': 'user-provided original image with alpha-only cutout',
        'source_name': args.source.name,
        'source_sha256': digest(source_bytes),
        'original_asset': '/images/ego-reference-original.png',
        'original_size': [400, 300],
        'original_byte_identical': original_path.read_bytes() == source_bytes,
        'cutout_asset': '/images/ego-reference-cutout.png',
        'cutout_sha256': digest(cutout_path.read_bytes()),
        'crop_xyxy': list(CROP),
        'output_size': list(output.size),
        'rgb_pixels_preserved': True,
        'resized': False,
        'generated_or_redrawn': False,
        'alpha_method': 'hand-traced contour polygon; 8x supersampling with Lanczos alpha downsample',
        'alpha_bbox': output.getchannel('A').getbbox(),
        'alpha_counts': {'transparent': histogram[0], 'opaque': histogram[255], 'antialiased': sum(histogram[1:255])},
        'contour_source_pixels': CONTOUR,
        'usage': 'Reference image illustration only; not a rotatable 3D reconstruction or measured vehicle/sensor geometry',
    }
    (args.output / 'ego-reference.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in metadata.items() if key != 'contour_source_pixels'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
