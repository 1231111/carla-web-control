"""Offline COCO validation tests; temporary fixtures are not training samples."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[5] / 'modules/algorithm_center/services/algorithm-service/domain/perception'))
from training.validate_dataset import DatasetError, validate


class DatasetValidationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'images').mkdir()
        (self.root / 'annotations').mkdir()
        self.manifest = {'schema_version': 1, 'image_root': 'images', 'annotation_source': 'human',
            'review_status': 'reviewed', 'group_by': 'scene',
            'splits': {name: {'annotations': f'annotations/{name}.json'} for name in ('train', 'val')}}
        self.data = {}
        for split_index, split in enumerate(('train', 'val')):
            images = []
            for number in (0, 1):
                name = f'{split}-{number}.png'
                Image.new('RGB', (16, 12), (20 + split_index * 70, number * 90, 0)).save(self.root / 'images' / name)
                images.append({'id': number + 10, 'file_name': name, 'width': 16, 'height': 12,
                    'scene_id': f'scene-{split}', 'sequence_id': f'sequence-{split}'})
            self.data[split] = {'images': images,
                'categories': [{'id': 1, 'name': 'person'}, {'id': 3, 'name': 'car'}],
                'annotations': [{'id': 100, 'image_id': 10, 'category_id': 1,
                    'bbox': [3, 2, 4, 8], 'iscrowd': 0}]}

    def run_validation(self):
        (self.root / 'manifest.json').write_text(json.dumps(self.manifest), encoding='utf-8')
        for split, data in self.data.items():
            (self.root / 'annotations' / f'{split}.json').write_text(json.dumps(data), encoding='utf-8')
        return validate(self.root / 'manifest.json')

    def test_valid_sparse_coco_ids_negative_images_and_decoder_warning(self):
        result = self.run_validation()
        self.assertTrue(result['valid'])
        self.assertEqual(result['splits']['train'], {'images': 2, 'annotations': 1,
            'person_instances': 1, 'person_positive_images': 1, 'person_negative_images': 1,
            'empty_annotation_images': 1, 'isolated_groups': 1})
        self.assertTrue(any('not drop-in compatible' in warning for warning in result['warnings']))

    def test_scene_leakage_is_rejected_even_different_sequence(self):
        for record in self.data['val']['images']:
            record['scene_id'] = 'scene-train'
        with self.assertRaisesRegex(DatasetError, 'scene leakage'):
            self.run_validation()

    def test_sequence_grouping_keeps_adjacent_frames_in_same_split(self):
        self.manifest['group_by'] = 'sequence'
        for record in self.data['val']['images']:
            record['scene_id'] = 'scene-train'
        self.assertTrue(self.run_validation()['valid'])
        for record in self.data['val']['images']:
            record['sequence_id'] = 'sequence-train'
        with self.assertRaisesRegex(DatasetError, 'sequence leakage'):
            self.run_validation()

    def test_duplicate_content_under_different_name_is_rejected(self):
        (self.root / 'images' / 'val-0.png').write_bytes((self.root / 'images' / 'train-0.png').read_bytes())
        with self.assertRaisesRegex(DatasetError, 'identical image content'):
            self.run_validation()

    def test_invalid_bbox_and_unknown_reference_are_rejected(self):
        original = deepcopy(self.data['val']['annotations'][0])
        for changes in ({'bbox': [-1, 0, 3, 4]}, {'bbox': [0, 0, 0, 3]},
                        {'bbox': [15, 1, 3, 4]}, {'bbox': [0, 0, float('nan'), 3]},
                        {'image_id': 999}, {'category_id': 999}, {'bbox': [True, 0, 3, 4]}):
            with self.subTest(changes=changes):
                self.data['val']['annotations'] = [{**original, **changes}]
                with self.assertRaises(DatasetError):
                    self.run_validation()

    def test_unreviewed_or_prediction_generated_labels_are_rejected(self):
        self.manifest['annotation_source'] = 'model_predictions'
        with self.assertRaisesRegex(DatasetError, 'model predictions'):
            self.run_validation()
        self.manifest['annotation_source'] = 'human'
        self.manifest['review_status'] = 'pending'
        with self.assertRaisesRegex(DatasetError, 'not been reviewed'):
            self.run_validation()

    def test_missing_images_wrong_dimensions_and_path_escape_are_rejected(self):
        original = deepcopy(self.data['val']['images'][0])
        for changes in ({'file_name': 'missing.png'}, {'width': 99}, {'file_name': '../manifest.json'},
                        {'file_name': str((self.root / 'images' / 'val-0.png').resolve())}):
            with self.subTest(changes=changes):
                self.data['val']['images'][0] = {**original, **changes}
                with self.assertRaises(DatasetError):
                    self.run_validation()

    def test_category_mapping_and_required_group_metadata_are_checked(self):
        self.data['val']['categories'][1]['name'] = 'truck'
        with self.assertRaisesRegex(DatasetError, 'category ids/names differ'):
            self.run_validation()
        self.data['val']['categories'][1]['name'] = 'car'
        del self.data['val']['images'][0]['sequence_id']
        with self.assertRaisesRegex(DatasetError, 'scene_id and sequence_id'):
            self.run_validation()

    def test_no_person_positive_split_fails_and_missing_negatives_warns(self):
        self.data['val']['annotations'] = []
        with self.assertRaisesRegex(DatasetError, 'no non-crowd person'):
            self.run_validation()
        for split in self.data:
            self.data[split]['annotations'].append({'id': 200, 'image_id': 10, 'category_id': 1,
                'bbox': [3, 2, 4, 8], 'iscrowd': 0})
            self.data[split]['annotations'].append({'id': 201, 'image_id': 11, 'category_id': 1,
                'bbox': [2, 1, 4, 8], 'iscrowd': 0})
        result = self.run_validation()
        self.assertTrue(any('no reviewed person-negative' in warning for warning in result['warnings']))
        # Crowd people are ignored for regular instance recall, but their
        # images must never be mislabeled as no-person negatives.
        for split in self.data:
            self.data[split]['annotations'][-1]['iscrowd'] = 1
        crowd_result = self.run_validation()
        self.assertEqual(crowd_result['splits']['val']['person_negative_images'], 0)


if __name__ == '__main__':
    unittest.main()
