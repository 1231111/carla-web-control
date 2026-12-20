"""Validate reviewed COCO annotations and scene/sequence-isolated dataset splits.

This tool reads saved files only. It neither annotates images nor treats detector
predictions as ground truth, and passing it is not an accuracy or training gate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from PIL import Image


class DatasetError(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise DatasetError(message)


def _load(path):
    with Path(path).open(encoding='utf-8-sig') as handle:
        return json.load(handle)


def _within(root, relative, label):
    _require(isinstance(relative, str) and bool(relative), f'{label}: expected relative path')
    name = Path(relative)
    _require(not name.is_absolute(), f'{label}: absolute paths are not allowed')
    path = (root / name).resolve()
    _require(path.is_relative_to(root.resolve()), f'{label}: path escapes dataset root')
    _require(path.is_file(), f'{label}: missing file {relative}')
    return path


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def validate(manifest_path):
    """Return factual counts; reject invalid labels, file or split leakage."""
    manifest_path = Path(manifest_path).resolve()
    manifest = _load(manifest_path)
    _require(isinstance(manifest, dict) and manifest.get('schema_version') == 1,
             'manifest: schema_version must be 1')
    _require(manifest.get('annotation_source') in {'human', 'verified_simulator_ground_truth'},
             'manifest: annotation_source must be human or verified_simulator_ground_truth; model predictions are not labels')
    _require(manifest.get('review_status') == 'reviewed', 'manifest: labels have not been reviewed')
    group_by = manifest.get('group_by', 'scene')
    _require(group_by in {'scene', 'sequence'}, 'manifest: group_by must be scene or sequence')
    image_root_name = manifest.get('image_root', 'images')
    _require(isinstance(image_root_name, str) and not Path(image_root_name).is_absolute(),
             'manifest: image_root must be relative')
    image_root = (manifest_path.parent / image_root_name).resolve()
    _require(image_root.is_relative_to(manifest_path.parent), 'manifest: image_root escapes dataset root')
    _require(image_root.is_dir(), 'manifest: image_root does not exist')
    splits = manifest.get('splits')
    _require(isinstance(splits, dict) and {'train', 'val'} <= splits.keys(),
             'manifest: train and val splits are required')
    _require(not (splits.keys() - {'train', 'val', 'test'}), 'manifest: unsupported split name')
    groups, files, contents, summaries = {}, {}, {}, {}
    reference_categories = None
    warnings = []
    for split, config in splits.items():
        _require(isinstance(config, dict), f'{split}: split config must be an object')
        annotation_path = _within(manifest_path.parent, config.get('annotations'), f'{split} annotations')
        data = _load(annotation_path)
        _require(isinstance(data, dict), f'{split}: COCO data must be an object')
        images, annotations, categories = (data.get(key) for key in ('images', 'annotations', 'categories'))
        _require(isinstance(images, list) and bool(images), f'{split}: images must be a nonempty list')
        _require(isinstance(annotations, list), f'{split}: annotations must be a list')
        _require(isinstance(categories, list) and bool(categories), f'{split}: categories must be nonempty')
        category_map = {}
        for category in categories:
            _require(isinstance(category, dict) and _id(category.get('id')),
                     f'{split}: invalid category id')
            cat_id, name = category['id'], category.get('name')
            _require(cat_id not in category_map and isinstance(name, str) and bool(name.strip()),
                     f'{split}: duplicate category or invalid category name')
            category_map[cat_id] = name
        _require(list(category_map.values()).count('person') == 1, f'{split}: exactly one person category is required')
        if reference_categories is None:
            reference_categories = category_map
        _require(category_map == reference_categories, f'{split}: category ids/names differ from train')
        image_map, person_counts, all_person_counts, all_counts, split_groups = {}, {}, {}, {}, set()
        for record in images:
            _require(isinstance(record, dict) and _id(record.get('id')), f'{split}: invalid image id')
            image_id = record['id']
            _require(image_id not in image_map, f'{split}: duplicate image id {image_id}')
            width, height = record.get('width'), record.get('height')
            _require(_id(width) and width > 0 and _id(height) and height > 0, f'{split}: invalid dimensions')
            scene, sequence = record.get('scene_id'), record.get('sequence_id')
            _require(all(isinstance(value, str) and bool(value.strip()) for value in (scene, sequence)),
                     f'{split}: every image requires scene_id and sequence_id')
            group = scene if group_by == 'scene' else (scene, sequence)
            _require(group not in groups or groups[group] == split,
                     f'{split}: {group_by} leakage across splits: {group!r}')
            groups[group] = split
            split_groups.add(group)
            image_path = _within(image_root, record.get('file_name'), f'{split} image')
            _require(image_path not in files, f'{split}: duplicate image file across records/splits')
            files[image_path] = split
            digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
            _require(digest not in contents or contents[digest] == split,
                     f'{split}: identical image content leaked across splits')
            contents[digest] = split
            with Image.open(image_path) as image:
                _require(image.size == (width, height), f'{split}: declared dimensions do not match image')
                image.verify()
            image_map[image_id] = record
            person_counts[image_id] = all_person_counts[image_id] = all_counts[image_id] = 0
        annotation_ids = set()
        for annotation in annotations:
            _require(isinstance(annotation, dict) and _id(annotation.get('id')), f'{split}: invalid annotation id')
            annotation_id = annotation['id']
            _require(annotation_id not in annotation_ids, f'{split}: duplicate annotation id')
            annotation_ids.add(annotation_id)
            image_id, cat_id = annotation.get('image_id'), annotation.get('category_id')
            _require(_id(image_id) and image_id in image_map, f'{split}: annotation refers to missing image')
            _require(_id(cat_id) and cat_id in category_map, f'{split}: annotation refers to missing category')
            bbox = annotation.get('bbox')
            _require(isinstance(bbox, list) and len(bbox) == 4 and all(
                isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
                for value in bbox), f'{split}: bbox must contain four finite numbers')
            x, y, width, height = bbox
            record = image_map[image_id]
            _require(x >= 0 and y >= 0 and width > 0 and height > 0
                     and x + width <= record['width'] and y + height <= record['height'],
                     f'{split}: bbox outside image or with nonpositive area')
            crowd = annotation.get('iscrowd', 0)
            _require(type(crowd) is int and crowd in (0, 1), f'{split}: iscrowd must be 0 or 1')
            all_counts[image_id] += 1
            if category_map[cat_id] == 'person':
                all_person_counts[image_id] += 1
                if not crowd:
                    person_counts[image_id] += 1
        positive = sum(value > 0 for value in person_counts.values())
        _require(positive > 0, f'{split}: no non-crowd person annotations')
        negatives = sum(value == 0 for value in all_person_counts.values())
        if not negatives:
            warnings.append(f'{split}: no reviewed person-negative images; false-positive assessment is incomplete')
        summaries[split] = {'images': len(images), 'annotations': len(annotations),
            'person_instances': sum(person_counts.values()), 'person_positive_images': positive,
            'person_negative_images': negatives, 'empty_annotation_images': sum(value == 0 for value in all_counts.values()),
            'isolated_groups': len(split_groups)}
    if len(reference_categories) != 80:
        warnings.append('Dataset is not an 80-class COCO head: a retrained reduced-class model is not drop-in compatible with the current 85-value runtime decoder.')
    return {'schema_version': 1, 'valid': True, 'annotation_source': manifest['annotation_source'],
        'group_by': group_by, 'splits': summaries, 'category_count': len(reference_categories),
        'warnings': warnings, 'limits': [
            'Declared review/provenance cannot be independently certified by this file checker.',
            'Valid files and disjoint groups do not prove dataset diversity, accuracy or sufficient sample count.',
            'No training, prediction-based labeling, engine calls or production changes were performed.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    try:
        result = validate(args.manifest)
    except (DatasetError, OSError, ValueError, TypeError) as error:
        print(json.dumps({'valid': False, 'error': str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
