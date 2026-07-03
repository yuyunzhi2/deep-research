# -*- coding: utf-8 -*-
import json, os, tempfile, sys, unittest, shutil

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
from dr_gen import extract_images, curate_images, apply_images


class TestExtractImages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.scraped = os.path.join(self.tmp, 'scraped')
        os.makedirs(self.scraped)
        self.datapool = os.path.join(self.tmp, 'data-pool.json')
        with open(self.datapool, 'w', encoding='utf-8') as f:
            json.dump([{"question": "q1", "facts": []}], f)

    def _write_html(self, name, url, html):
        path = os.path.join(self.scraped, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(f'<!-- url: {url} -->\n' + html)

    def test_filters_noise_and_keeps_real_images(self):
        self._write_html('a.html', 'https://example.com/a', '''
            <img src="https://example.com/a/photo.jpg" alt="market chart">
            <img src="https://www.gravatar.com/avatar/abc" alt="avatar">
            <img src="https://example.com/icon.png" alt="site icon">
            <img src="https://google-analytics.com/pixel.gif" alt="">
            <img src="data:image/png;base64,xxxx" alt="inline">
            <img src="https://example.com/a/blank1x1.gif" alt="">
        ''')
        extract_images(self.datapool, self.scraped)
        with open(self.datapool, encoding='utf-8') as f:
            dp = json.load(f)
        imgs = dp.get('images', []) if isinstance(dp, dict) else []
        urls = [i['url'] for i in imgs]
        self.assertIn('https://example.com/a/photo.jpg', urls)
        self.assertNotIn('https://www.gravatar.com/avatar/abc', urls)
        self.assertNotIn('https://example.com/icon.png', urls)
        self.assertNotIn('https://google-analytics.com/pixel.gif', urls)
        self.assertEqual(len(imgs), 1)


class TestCurateImages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.chapters = os.path.join(self.tmp, 'chapters')
        os.makedirs(self.chapters)
        self.assets = os.path.join(self.tmp, 'assets')
        self.verify = os.path.join(self.tmp, 'images-to-verify.json')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _patch_download(self):
        import dr_gen
        def fake(req, *a, **k):
            class R:
                def __init__(self): self._buf = b'fakeimg' * 100  # >500 bytes to pass size check
                def read(self): return self._buf
                def __enter__(self): return self
                def __exit__(self, *a): pass
                def info(self):
                    class H:
                        def get_content_type(self): return 'image/jpeg'
                    return H()
            return R()
        orig = dr_gen.urllib.request.urlopen
        dr_gen.urllib.request.urlopen = fake
        return orig

    def test_parses_placeholder_and_downloads(self):
        chapter = os.path.join(self.chapters, 'chapter-1.md')
        with open(chapter, 'w', encoding='utf-8') as f:
            f.write(u'### 1.1 \u6d4b\u8bd5\u5b50\u8282\n\n\u6b63\u6587\u6bb5\u843d\u3002\n\n[IMG:1.1|https://x.com/a.jpg|\u56feA|https://x.com/b.jpg|\u56feB]\n')
        orig = self._patch_download()
        try:
            result = curate_images(self.chapters, self.assets, self.verify)
        finally:
            import dr_gen
            dr_gen.urllib.request.urlopen = orig
        self.assertTrue(os.path.isdir(self.assets))
        files = os.listdir(self.assets)
        self.assertGreaterEqual(len(files), 2)
        with open(self.verify, encoding='utf-8') as f:
            v = json.load(f)
        self.assertEqual(len(v), 1)
        self.assertEqual(v[0]['subsection_id'], '1.1')
        self.assertGreaterEqual(len(v[0]['candidates']), 2)
        self.assertIn(u'\u6b63\u6587', v[0]['text_snippet'])

    def test_handles_no_placeholder(self):
        chapter = os.path.join(self.chapters, 'chapter-2.md')
        with open(chapter, 'w', encoding='utf-8') as f:
            f.write(u'### 2.1 \u65e0\u56fe\u5b50\u8282\n\n\u53ea\u6709\u6b63\u6587\u3002\n')
        orig = self._patch_download()
        try:
            result = curate_images(self.chapters, self.assets, self.verify)
        finally:
            import dr_gen
            dr_gen.urllib.request.urlopen = orig
        self.assertEqual(result['placeholders'], 0)


class TestApplyImages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.chapters = os.path.join(self.tmp, 'chapters')
        os.makedirs(self.chapters)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_replaces_with_chosen_and_removes_none(self):
        c1 = os.path.join(self.chapters, 'chapter-1.md')
        with open(c1, 'w', encoding='utf-8') as f:
            f.write(u'### 1.1 A\n\n\u6b63\u6587A\u3002\n\n[IMG:1.1|https://x.com/a.jpg|\u56feA]\n')
        c2 = os.path.join(self.chapters, 'chapter-2.md')
        with open(c2, 'w', encoding='utf-8') as f:
            f.write(u'### 2.1 B\n\n\u6b63\u6587B\u3002\n\n[IMG:2.1|https://x.com/b.jpg|\u56feB]\n')
        verified = os.path.join(self.tmp, 'verified.json')
        with open(verified, 'w', encoding='utf-8') as f:
            json.dump([
                {'chapter': '1', 'subsection_id': '1.1',
                 'chosen_local_path': '/abs/reports/zh/assets/img-1-abc.jpg', 'alt': u'\u56feA'},
                {'chapter': '2', 'subsection_id': '2.1', 'chosen_local_path': '', 'alt': ''}
            ], f)
        result = apply_images(self.chapters, verified, assets_base='/abs/reports/zh/assets')
        with open(c1, encoding='utf-8') as f:
            t1 = f.read()
        with open(c2, encoding='utf-8') as f:
            t2 = f.read()
        self.assertIn('![\u56feA](assets/img-1-abc.jpg)', t1)
        self.assertNotIn('[IMG:', t1)
        self.assertNotIn('[IMG:', t2)
        self.assertNotIn('![', t2)

    def test_unverified_placeholder_removed(self):
        c = os.path.join(self.chapters, 'chapter-3.md')
        with open(c, 'w', encoding='utf-8') as f:
            f.write(u'### 3.1 C\n\n\u6b63\u6587\u3002\n\n[IMG:3.1|https://x.com/c.jpg|\u56feC]\n')
        verified = os.path.join(self.tmp, 'verified.json')
        with open(verified, 'w', encoding='utf-8') as f:
            json.dump([], f)
        apply_images(self.chapters, verified, assets_base='/abs/reports/zh/assets')
        with open(c, encoding='utf-8') as f:
            t = f.read()
        self.assertNotIn('[IMG:', t)


if __name__ == '__main__':
    unittest.main()
