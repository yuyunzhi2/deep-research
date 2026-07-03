import json, os, tempfile, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
from dr_gen import extract_images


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


if __name__ == '__main__':
    unittest.main()
