# -*- coding: utf-8 -*-
import json, os, tempfile, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
from dr_check import check_datapool


class TestDatapoolWrap(unittest.TestCase):
    def _make(self, data):
        f = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
        json.dump(data, f, ensure_ascii=False)
        f.close()
        return f.name

    def test_object_wrapped_passes(self):
        path = self._make({'sub_questions': [
            {'question': 'q1', 'src': ['s1'],
             'facts': [{'src': 's1', 'yr': '2026', 'met': 'm', 'val': 1, 'u': '',
                        'ctx': '', 'url': 'http://x', 'title': 't',
                        'conf': 'high', 'data_type': 'actual'}],
             'controversies': [], 'gaps': []}
        ], 'images': []})
        result = check_datapool(path, mode='quick')
        os.unlink(path)
        self.assertTrue(result['passed'], result.get('issues'))

    def test_plain_list_still_passes(self):
        path = self._make([
            {'question': 'q1', 'src': ['s1'],
             'facts': [{'src': 's1', 'yr': '2026', 'met': 'm', 'val': 1, 'u': '',
                        'ctx': '', 'url': 'http://x', 'title': 't',
                        'conf': 'high', 'data_type': 'actual'}],
             'controversies': [], 'gaps': []}
        ])
        result = check_datapool(path, mode='quick')
        os.unlink(path)
        self.assertTrue(result['passed'], result.get('issues'))
