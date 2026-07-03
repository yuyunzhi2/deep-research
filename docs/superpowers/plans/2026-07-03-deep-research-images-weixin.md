# Deep-Research 配图与微信公众号源增强 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 deep-research 报告每个子节配一张契合正文的本地图片，并新增微信公众号搜索源。

**Architecture:** 在现有 4-Task 流水线插入 Task 3.5（主 agent 执行的图片校验/落地），由三个新 `dr_tools.py` 子命令支撑（`extract-images` / `curate-images` / `apply-images`）。微信源通过 `sources.json` 新增条目 + `fetch` 字段接入 Layer 3，task2 prompt 说明抓取规则。

**Tech Stack:** Python 3（argparse、urllib、json、re、hashlib、pathlib），现有 `dr_tools.py` CLI 模式，无新增运行时依赖。

**参考文件:**
- Design: [design](/D:/git/codexworkspace/deep-research/docs/superpowers/specs/2026-07-03-deep-research-images-weixin-design.md)
- 现有 CLI: [dr_tools.py](/D:/git/codexworkspace/deep-research/tools/dr_tools.py)（dispatcher）、[dr_gen.py](/D:/git/codexworkspace/deep-research/tools/dr_gen.py)（generate 函数）、[dr_check.py](/D:/git/codexworkspace/deep-research/tools/dr_check.py)（check 函数）

---

## 文件结构

| 文件 | 责任 | 动作 |
|:-----|:-----|:-----|
| `sources.json` | 优质源列表 | 修改：+`weixin_sogou` 条目、+`fetch` 字段说明 |
| `tools/dr_gen.py` | generate 类函数 | 修改：新增 `extract_images` / `curate_images` / `apply_images` 三个函数 |
| `tools/dr_tools.py` | CLI dispatcher | 修改：注册三个新子命令并 dispatch |
| `prompts/task2_data_collection.md` | Task2 指令 | 修改：微信源抓取说明、图片采集、SearXNG 图搜兜底 |
| `prompts/task3_chapter_agent.md` | Task3 指令 | 修改：`[IMG:...]` 占位规则 |
| `SKILL.md` | 主流程说明 | 修改：新增 Task 3.5 流程、配图质量标准 |
| `tests/test_image_tools.py` | 单测 | 新建：覆盖三个新函数 |
| `tests/test_datapool_wrap.py` | 单测 | 新建：check-datapool 兼容包装 |

约定：新代码遵循 `dr_gen.py` 既有风格——函数签名 `(filepath, ...) -> dict`，返回 `{passed, issues, ...}`，UTF-8 无 BOM 读写，不引入第三方依赖（`urllib`/`html.parser`/`hashlib` 均为标准库）。

---

## Task 1: 微信公众号源接入 sources.json

**Files:**
- Modify: `sources.json`

- [ ] **Step 1: 在 sources.json 末尾追加 weixin_sogou 条目**

在 `weibo` 条目之后追加（保持 JSON 数组合法）：

```json
    {
      "id": "weixin_sogou",
      "name": "微信公众号（搜狗）",
      "type": "media",
      "url_template": "https://weixin.sogou.com/weixin?type=2&query={query}",
      "lang": ["zh"],
      "health_url": "https://weixin.sogou.com",
      "priority": 2,
      "fetch": "stealthy"
    }
```

- [ ] **Step 2: 在 sources.json 顶部 description 补充 fetch 字段说明**

将 `description` 字段改为：

```json
"description": "Deep-research 优质源列表。Task 2 启动时自动读取，按存活状态动态注入 prompt。死源自动跳过，不影响流程。可选字段 fetch 指定抓取方式（stealthy/dynamic/get，默认 get）。"
```

- [ ] **Step 3: 校验 JSON 合法性**

Run: `python -c "import json; json.load(open('sources.json', encoding='utf-8')); print('ok')"`
Expected: `ok`

- [ ] **Step 4: Commit**

```bash
git add sources.json
git commit -m "feat(sources): add weixin sogou source with stealthy fetch"
```

---

## Task 2: extract-images 子命令

**Files:**
- Modify: `tools/dr_gen.py`（新增 `extract_images` 函数）
- Modify: `tools/dr_tools.py`（注册并 dispatch `extract-images`）
- Create: `tests/test_image_tools.py`

**数据流:** `{TMPDIR}/scraped/*.html` → 解析 `<img>` → 过滤 → 写回 `data-pool.json` 的 `images[]` 字段。

### 设计

`extract_images` 扫描 `--scraped-dir` 下所有 `.html`，用 `html.parser` 提取 `<img src>` 与 `alt`，过滤后按 `parent_url`（从文件首行注释 `<!-- url: ... -->` 反查）分组。结果 merge 进 `data-pool.json` 顶层新增的 `images` 数组。

**过滤规则**（剔除噪声）：
- URL 域名在黑名单（`gravatar.com`、`google-analytics`、`googletagmanager`、`doubleclick`、`facebook.net`、`cnzz`、`umeng`、`baidu.com/hm`、`pixel`、`beacon`）。
- `alt` 或文件名匹配图标/头像关键词（`icon`、`logo`、`avatar`、`loading`、`placeholder`、`spinner`、`sprite`、`track`）。
- URL 含 `1x1`、`blank`、`spacer` 等像素图标志。
- 无 `src` 或 `src` 以 `data:` 开头（base64 内联，不下载）。
- 重复 URL（同一图多页引用，保留首次出现的 parent_url）。

**HTML 文件命名约定:** 每个 `.html` 文件首行必须是注释 `<!-- url: https://... -->`。

- [ ] **Step 1: 写失败测试 — 噪声图被过滤**

Create `tests/test_image_tools.py`:

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m unittest tests.test_image_tools -v`
Expected: FAIL with `ImportError: cannot import name 'extract_images'`

- [ ] **Step 3: 实现 extract_images**

在 `tools/dr_gen.py` 顶部 import 区追加（如未引入）：

```python
import os
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
```

在 `dr_gen.py` 末尾追加函数：

```python
_IMG_NOISE_DOMAINS = (
    'gravatar.com', 'google-analytics.com', 'googletagmanager.com',
    'doubleclick.net', 'connect.facebook.net', 'cnzz.com', 'umeng.com',
    'hm.baidu.com', 'pixel', 'beacon', 'clarity.ms', 'hotjar.com',
)
_IMG_NOISE_KEYWORDS = (
    'icon', 'logo', 'avatar', 'loading', 'placeholder', 'spinner',
    'sprite', 'track', 'favicon', 'blank', 'spacer', '1x1', 'pixel',
)


def _is_noise_image(url: str, alt: str) -> bool:
    if not url or url.startswith('data:'):
        return True
    low = url.lower()
    if any(d in low for d in _IMG_NOISE_DOMAINS):
        return True
    blob = f'{url} {alt}'.lower()
    if any(k in blob for k in _IMG_NOISE_KEYWORDS):
        return True
    return False


class _ImgExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != 'img':
            return
        src = ''
        alt = ''
        for k, v in attrs:
            if k == 'src' and v:
                src = v
            elif k == 'alt' and v:
                alt = v
        if src and not _is_noise_image(src, alt):
            self.images.append({'url': src, 'alt': alt})


_URL_COMMENT_RE = re.compile(r'^<!--\s*url:\s*(\S+?)\s*-->')


def extract_images(datapool_path: str, scraped_dir: str) -> dict:
    """Scan scraped HTML files, extract candidate images, merge into data-pool.json.

    Each .html file's first line must be: <!-- url: https://... -->
    Returns dict {passed, issues, images_added, images_total}.
    Writes images[] array into the top-level data-pool.json (object-wrapped).
    """
    import json as _json
    issues = []
    with open(datapool_path, 'r', encoding='utf-8-sig') as f:
        data = _json.load(f)

    if not os.path.isdir(scraped_dir):
        return {'passed': False, 'issues': [f'scraped_dir not found: {scraped_dir}'],
                'images_added': 0, 'images_total': 0}

    seen_urls = set()
    collected = []
    for name in sorted(os.listdir(scraped_dir)):
        if not name.endswith('.html'):
            continue
        path = os.path.join(scraped_dir, name)
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read()
        parent_url = ''
        m = _URL_COMMENT_RE.match(text.lstrip())
        if m:
            parent_url = m.group(1)
        else:
            issues.append(f'{name}: missing <!-- url: ... --> first line, skipped')
            continue
        parser = _ImgExtractor()
        try:
            parser.feed(text)
        except Exception as e:
            issues.append(f'{name}: HTML parse error {e}')
            continue
        for img in parser.images:
            if img['url'] in seen_urls:
                continue
            seen_urls.add(img['url'])
            domain = urlparse(img['url']).netloc
            collected.append({
                'url': img['url'],
                'alt': img['alt'],
                'parent_url': parent_url,
                'src_domain': domain,
                'origin': 'scraped',
            })

    # data-pool.json original structure is a list; wrap to object to carry images.
    if isinstance(data, list):
        out = {'sub_questions': data, 'images': collected}
    else:
        out = data
        out['images'] = collected
    with open(datapool_path, 'w', encoding='utf-8') as f:
        _json.dump(out, f, ensure_ascii=False, indent=2)

    return {'passed': True, 'issues': issues,
            'images_added': len(collected), 'images_total': len(collected)}
```

注意：data-pool.json 原结构是 list（子问题数组）。`extract_images` 将 list 包成 `{sub_questions: [...], images: [...]}` 对象。`check-datapool` 需兼容此包装（Task 5 处理）。

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m unittest tests.test_image_tools.TestExtractImages -v`
Expected: PASS

- [ ] **Step 5: 注册子命令并 dispatch**

在 `tools/dr_tools.py` 的 `# ── Generate subcommands ──` 区块末尾（`assemble-report` 之后）追加：

```python
    p = sub.add_parser('extract-images',
                       help='Extract candidate images from scraped HTML into data-pool.json')
    p.add_argument('--datapool', required=True, help='Path to data-pool.json')
    p.add_argument('--scraped-dir', required=True, help='Dir of scraped .html files')
```

在 dispatch 区块 `# ── Dispatch: generate ──` 末尾追加：

```python
    elif args.command == 'extract-images':
        from dr_gen import extract_images
        result = extract_images(args.datapool, args.scraped_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        sys.exit(0 if result['passed'] else 1)
```

- [ ] **Step 6: Commit**

```bash
git add tools/dr_gen.py tools/dr_tools.py tests/test_image_tools.py
git commit -m "feat(tools): add extract-images subcommand for candidate image extraction"
```

---

## Task 3: curate-images 子命令

**Files:**
- Modify: `tools/dr_gen.py`（新增 `curate_images` 函数）
- Modify: `tools/dr_tools.py`（注册并 dispatch）
- Modify: `tests/test_image_tools.py`

### 设计

扫描 `{TMPDIR}/chapters/chapter-*.md` 中的 `[IMG:子节id|首选图url|alt|候选2url|候选2alt|候选3url|候选3alt]` 占位标记。对每个标记的候选 URL 下载到 `{SKILLDIR}/reports/{LANG}/assets/img-{N}-{seq}.ext`（按 url hash 去重，同一图只下载一次）。输出 `{TMPDIR}/images-to-verify.json`，每项含 `{chapter, subsection_id, candidates: [{local_path, url, alt}], text_snippet}`（text_snippet = 占位标记所在子节的正文片段，供主 agent 识图比对）。

下载用 `urllib.request`，timeout 15s，失败跳过该候选。文件扩展名从 URL 或 Content-Type 推断，默认 `.jpg`。

- [ ] **Step 1: 写失败测试 — 下载并生成清单**

追加到 `tests/test_image_tools.py`：

```python
import shutil
from dr_gen import curate_images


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
        """Replace urlopen with a fake that writes a tiny file."""
        import dr_gen
        def fake(req, *a, **k):
            class R:
                def __init__(self): self._buf = b'fakeimg'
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
            f.write('### 1.1 测试子节\n\n正文段落。\n\n[IMG:1.1|https://x.com/a.jpg|图A|https://x.com/b.jpg|图B]\n')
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
        self.assertIn('正文段落', v[0]['text_snippet'])

    def test_handles_no_placeholder(self):
        chapter = os.path.join(self.chapters, 'chapter-2.md')
        with open(chapter, 'w', encoding='utf-8') as f:
            f.write('### 2.1 无图子节\n\n只有正文。\n')
        orig = self._patch_download()
        try:
            result = curate_images(self.chapters, self.assets, self.verify)
        finally:
            import dr_gen
            dr_gen.urllib.request.urlopen = orig
        self.assertEqual(result['placeholders'], 0)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m unittest tests.test_image_tools.TestCurateImages -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: 实现 curate_images**

在 `dr_gen.py` 顶部确保 `import urllib.request`、`import hashlib`。末尾追加：

```python
_IMG_PLACEHOLDER_RE = re.compile(
    r'\[IMG:([^|\]]+)\|([^|\]]+)\|([^|\]]+)(?:\|([^|\]]+)\|([^|\]]+))?(?:\|([^|\]]+)\|([^|\]]+))?\]'
)
_SUBSECTION_RE = re.compile(r'^###\s+([\d.]+)\s+(.*)$', re.MULTILINE)


def _ext_from_url(url: str, content_type: str = '') -> str:
    ct_map = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/gif': '.gif',
              'image/webp': '.webp', 'image/svg+xml': '.svg'}
    if content_type in ct_map:
        return ct_map[content_type]
    path = urlparse(url).path
    for ext in ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg'):
        if path.lower().endswith(ext):
            return ext
    return '.jpg'


def _download_image(url: str, dest_dir: str, seq: str) -> str | None:
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
            info = resp.info()
            ct = info.get_content_type() if hasattr(info, 'get_content_type') else ''
        ext = _ext_from_url(url, ct)
        h = hashlib.md5(url.encode('utf-8')).hexdigest()[:8]
        fname = f'img-{seq}-{h}{ext}'
        path = os.path.join(dest_dir, fname)
        with open(path, 'wb') as f:
            f.write(data)
        return path
    except Exception:
        return None


def curate_images(chapters_dir: str, assets_dir: str, verify_path: str) -> dict:
    """Scan chapter files for [IMG:...] placeholders, download candidates,
    write images-to-verify.json for main agent multimodal review.

    Returns {passed, issues, placeholders, downloaded}.
    """
    issues = []
    os.makedirs(assets_dir, exist_ok=True)
    downloaded_cache = {}
    to_verify = []
    placeholder_count = 0

    files = sorted(f for f in os.listdir(chapters_dir)
                   if f.startswith('chapter-') and f.endswith('.md'))
    for fname in files:
        chap_num = ''.join(c for c in fname if c.isdigit()) or '0'
        path = os.path.join(chapters_dir, fname)
        with open(path, 'r', encoding='utf-8') as f:
            text = f.read()
        snippets = {}
        for m in _SUBSECTION_RE.finditer(text):
            sid = m.group(1)
            rest = text[m.end():]
            snippets[sid] = rest[:300].strip()
        for m in _IMG_PLACEHOLDER_RE.finditer(text):
            placeholder_count += 1
            sid = m.group(1).strip()
            pairs = []
            i = 2
            while i + 1 <= len(m.groups()) and m.group(i) and m.group(i + 1):
                pairs.append((m.group(i).strip(), m.group(i + 1).strip()))
                i += 2
            if not pairs:
                continue
            candidates = []
            for url, alt in pairs:
                if url.upper() == 'NONE':
                    continue
                if url in downloaded_cache:
                    local = downloaded_cache[url]
                else:
                    local = _download_image(url, assets_dir, chap_num)
                    downloaded_cache[url] = local
                if local:
                    candidates.append({'local_path': local, 'url': url, 'alt': alt})
            if candidates:
                to_verify.append({
                    'chapter': chap_num,
                    'subsection_id': sid,
                    'candidates': candidates,
                    'text_snippet': snippets.get(sid, ''),
                })

    with open(verify_path, 'w', encoding='utf-8') as f:
        json.dump(to_verify, f, ensure_ascii=False, indent=2)

    return {'passed': True, 'issues': issues,
            'placeholders': placeholder_count, 'downloaded': len(downloaded_cache)}
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m unittest tests.test_image_tools.TestCurateImages -v`
Expected: PASS

- [ ] **Step 5: 注册子命令并 dispatch**

`dr_tools.py` Generate 区块追加：

```python
    p = sub.add_parser('curate-images',
                       help='Download placeholder candidate images and build verify list')
    p.add_argument('--chapters-dir', required=True)
    p.add_argument('--assets-dir', required=True, help='Output dir for downloaded images')
    p.add_argument('--verify', required=True, help='Output path for images-to-verify.json')
```

dispatch 区块追加：

```python
    elif args.command == 'curate-images':
        from dr_gen import curate_images
        result = curate_images(args.chapters_dir, args.assets_dir, args.verify)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        sys.exit(0 if result['passed'] else 1)
```

- [ ] **Step 6: Commit**

```bash
git add tools/dr_gen.py tools/dr_tools.py tests/test_image_tools.py
git commit -m "feat(tools): add curate-images subcommand for candidate download + verify list"
```

---

## Task 4: apply-images 子命令

**Files:**
- Modify: `tools/dr_gen.py`（新增 `apply_images` 函数）
- Modify: `tools/dr_tools.py`（注册并 dispatch）
- Modify: `tests/test_image_tools.py`

### 设计

输入 `{TMPDIR}/images-verified.json`（主 agent 校验后写出，结构同 `images-to-verify.json` 但每项多了 `chosen_local_path` 字段，空表示该子节无图）。扫描 `chapter-*.md`，把对应 `[IMG:子节id|...]` 替换为 `![alt](assets/img-...ext)`（路径转为相对 `assets/` 的形式）或整行删除（无 chosen）。未被校验的占位默认删除（安全降级）。

- [ ] **Step 1: 写失败测试 — 替换与删除**

追加到 `tests/test_image_tools.py`：

```python
from dr_gen import apply_images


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
            f.write('### 1.1 A\n\n正文A。\n\n[IMG:1.1|https://x.com/a.jpg|图A]\n')
        c2 = os.path.join(self.chapters, 'chapter-2.md')
        with open(c2, 'w', encoding='utf-8') as f:
            f.write('### 2.1 B\n\n正文B。\n\n[IMG:2.1|https://x.com/b.jpg|图B]\n')
        verified = os.path.join(self.tmp, 'verified.json')
        with open(verified, 'w', encoding='utf-8') as f:
            json.dump([
                {'chapter': '1', 'subsection_id': '1.1',
                 'chosen_local_path': '/abs/reports/zh/assets/img-1-abc.jpg', 'alt': '图A'},
                {'chapter': '2', 'subsection_id': '2.1', 'chosen_local_path': '', 'alt': ''}
            ], f)
        result = apply_images(self.chapters, verified, assets_base='/abs/reports/zh/assets')
        with open(c1, encoding='utf-8') as f:
            t1 = f.read()
        with open(c2, encoding='utf-8') as f:
            t2 = f.read()
        self.assertIn('![图A](assets/img-1-abc.jpg)', t1)
        self.assertNotIn('[IMG:', t1)
        self.assertNotIn('[IMG:', t2)
        self.assertNotIn('![', t2)

    def test_unverified_placeholder_removed(self):
        c = os.path.join(self.chapters, 'chapter-3.md')
        with open(c, 'w', encoding='utf-8') as f:
            f.write('### 3.1 C\n\n正文。\n\n[IMG:3.1|https://x.com/c.jpg|图C]\n')
        verified = os.path.join(self.tmp, 'verified.json')
        with open(verified, 'w', encoding='utf-8') as f:
            json.dump([], f)
        apply_images(self.chapters, verified, assets_base='/abs/reports/zh/assets')
        with open(c, encoding='utf-8') as f:
            t = f.read()
        self.assertNotIn('[IMG:', t)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m unittest tests.test_image_tools.TestApplyImages -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: 实现 apply_images**

在 `dr_gen.py` 追加：

```python
def _rel_path(abs_path: str, base: str) -> str:
    try:
        return 'assets/' + os.path.relpath(abs_path, base).replace('\\', '/')
    except ValueError:
        return os.path.basename(abs_path).replace('\\', '/')


def apply_images(chapters_dir: str, verified_path: str, assets_base: str) -> dict:
    """Replace [IMG:...] placeholders per verified choices, or remove them.

    verified_path: JSON list of {chapter, subsection_id, chosen_local_path, alt}.
    assets_base: absolute path to the reports/{LANG}/assets dir, for rel path calc.
    Returns {passed, issues, replaced, removed}.
    """
    issues = []
    with open(verified_path, 'r', encoding='utf-8-sig') as f:
        verified = json.load(f)
    chosen = {}
    for v in verified:
        key = (str(v.get('chapter', '')), str(v.get('subsection_id', '')))
        chosen[key] = (v.get('chosen_local_path', ''), v.get('alt', ''))

    replaced = 0
    removed = 0
    files = sorted(f for f in os.listdir(chapters_dir)
                   if f.startswith('chapter-') and f.endswith('.md'))
    for fname in files:
        chap_num = ''.join(c for c in fname if c.isdigit()) or '0'
        path = os.path.join(chapters_dir, fname)
        with open(path, 'r', encoding='utf-8') as f:
            text = f.read()

        def _sub(m):
            nonlocal replaced, removed
            sid = m.group(1).strip()
            key = (chap_num, sid)
            local, alt = chosen.get(key, ('', ''))
            if local:
                rel = _rel_path(local, assets_base)
                a = alt or (m.group(3).strip() if m.lastindex >= 3 else '')
                replaced += 1
                return f'![{a}]({rel})'
            else:
                removed += 1
                return ''

        new_text = _IMG_PLACEHOLDER_RE.sub(_sub, text)
        new_text = re.sub(r'\n{3,}', '\n\n', new_text)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(new_text)

    return {'passed': True, 'issues': issues,
            'replaced': replaced, 'removed': removed}
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m unittest tests.test_image_tools.TestApplyImages -v`
Expected: PASS

- [ ] **Step 5: 注册子命令并 dispatch**

`dr_tools.py` Generate 区块追加：

```python
    p = sub.add_parser('apply-images',
                       help='Replace [IMG:...] placeholders with verified images or remove')
    p.add_argument('--chapters-dir', required=True)
    p.add_argument('--verified', required=True, help='Path to images-verified.json')
    p.add_argument('--assets-base', required=True, help='Absolute path to reports/{LANG}/assets')
```

dispatch 区块追加：

```python
    elif args.command == 'apply-images':
        from dr_gen import apply_images
        result = apply_images(args.chapters_dir, args.verified, args.assets_base)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        sys.exit(0 if result['passed'] else 1)
```

- [ ] **Step 6: Commit**

```bash
git add tools/dr_gen.py tools/dr_tools.py tests/test_image_tools.py
git commit -m "feat(tools): add apply-images subcommand for placeholder injection/removal"
```

---

## Task 5: check-datapool 兼容 images 包装结构

**Files:**
- Modify: `tools/dr_check.py`
- Create: `tests/test_datapool_wrap.py`

### 背景

Task 2 的 `extract_images` 把 data-pool.json 从 list 包成对象。现有 `check_datapool` 期望纯 list。需兼容两种形态。

- [ ] **Step 1: 读取 check_datapool 现有实现**

Run: `python -c "import re; t=open('tools/dr_check.py',encoding='utf-8').read(); m=re.search(r'def check_datapool.*?(?=\ndef )', t, re.S); print(m.group(0)[:1500] if m else 'not found')"`

记录其读取方式（`json.load` 后直接当 list 遍历）。

- [ ] **Step 2: 写失败测试 — 对象包装也能通过校验**

Create `tests/test_datapool_wrap.py`:

```python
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
```

- [ ] **Step 3: 运行确认失败**

Run: `python -m unittest tests.test_datapool_wrap -v`
Expected: 至少 `test_object_wrapped_passes` FAIL。

- [ ] **Step 4: 修改 check_datapool 兼容包装**

在 `check_datapool` 函数开头，`json.load` 之后追加：

```python
    # 兼容 extract_images 的对象包装 {sub_questions: [...], images: [...]}
    if isinstance(data, dict) and 'sub_questions' in data:
        data = data['sub_questions']
```

- [ ] **Step 5: 运行确认通过**

Run: `python -m unittest tests.test_datapool_wrap -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add tools/dr_check.py tests/test_datapool_wrap.py
git commit -m "fix(check): make check-datapool tolerate object-wrapped data-pool with images"
```

---

## Task 6: Task2 prompt — 微信源抓取说明 + 图片采集 + 图搜兜底

**Files:**
- Modify: `prompts/task2_data_collection.md`

- [ ] **Step 1: 在 Layer 3 优质源说明处追加微信源特殊处理**

找到 `**Layer 3 — sources.json 优质源**` 段落，在其后追加子段落：

```markdown
**微信源特殊处理**：当源条目含 `fetch: stealthy`（如 `weixin_sogou`）时，搜索结果页用 `scrapling_bulk_stealthy_fetch`（而非默认 `get`）抓取。从返回内容中提取所有 `mp.weixin.qq.com/s/...` 链接，追加进 Step 4 抓取队列（公众号文章全文走正常 Step 4 Scrapling 抓取）。搜狗频控/验证码导致抓取失败 → 跳过该源，不影响其他源。
```

- [ ] **Step 2: 在 Step 4 Scrapling 抓取处追加 HTML 持久化要求**

找到 `Step 4 — Scrapling 批量抓取` 段落，在抓取调用说明后追加：

```markdown
**图片候选采集（与抓取并行）**：每篇成功抓取的页面，将其原始 HTML 写入 `{TMPDIR}/scraped/<hash>.html`，文件首行必须是 `<!-- url: {原始URL} -->` 注释（供 `extract-images` 反查来源）。写完后调用：

```
python {TOOLSDIR}/dr_tools.py extract-images --datapool {TMPDIR}/data-pool.json --scraped-dir {TMPDIR}/scraped
```

该命令从 HTML 提取候选图（过滤图标/头像/追踪像素），写入 data-pool.json 的 `images[]` 字段。
```

- [ ] **Step 3: 在 Step 3 兜底层追加 SearXNG 图搜补强**

找到 `Step 3 — 免费数据源补强` 段落末尾，追加：

```markdown
**图片兜底（SearXNG 图搜）**：当某子问题在 data-pool 的 `images[]` 中候选图 < 2 张时，用 SearXNG 图片搜索补强：

```
webfetch(url="https://search.h33.top/search?q={URL编码的子问题关键词}&categories=images&format=json", timeout=10)
```

从返回 JSON 的 `results[].img_src` 取图 URL，连同 `results[].url`（source page）写入 `images[]`，标 `origin=searxng`。每子问题最多补 3 张。失败则跳过，不阻塞。
```

- [ ] **Step 4: 在硬规则区追加图片采集相关约束**

在 `## 硬规则` 列表末尾追加：

```markdown
8. **图片采集不阻塞**：`extract-images` 失败或 `images[]` 为空时，报告照常产出（Task3 写 `[IMG:NONE]`，Task3.5 跳过该子节配图）。
9. **微信源仅 {LANG}=zh 启用**：`weixin_sogou` 的 `lang=["zh"]`，非中文主题自动跳过。
```

- [ ] **Step 5: Commit**

```bash
git add prompts/task2_data_collection.md
git commit -m "feat(prompt): task2 weixin source + image extraction + searxng image fallback"
```

---

## Task 7: Task3 prompt — [IMG:...] 占位规则

**Files:**
- Modify: `prompts/task3_chapter_agent.md`

- [ ] **Step 1: 在 task3 prompt 的格式规范区追加占位规则**

找到 `### 格式` 段落，在其后追加新子段：

```markdown
### 配图占位规则

每个子节（`### N.x`）必须在正文中合适位置插入一个图片占位标记，格式严格如下：

```
[IMG:子节id|首选图url|alt描述|候选2url|候选2alt|候选3url|候选3alt]
```

- 子节id = 子节编号（如 `1.1`、`2.3`），与 `###` 后编号一致
- 候选图来自 data-pool.json 的 `images[]` 字段，优先选与该子节所引用来源（`facts[].url`）同 parent_url 的图
- 每子节提供 1-3 个候选，按契合度排序
- 该子节无候选图 → 写 `[IMG:NONE]`
- 占位标记独占一行，放在该子节正文末尾（表格之后、过渡句之前也可）
- 占位不渲染为图片，仅记录选择意图；图片下载与校验由 Task 3.5 处理

**选图原则**：图表/数据可视化 > 实景图 > 概念图；避免纯装饰图。
```

- [ ] **Step 2: Commit**

```bash
git add prompts/task3_chapter_agent.md
git commit -m "feat(prompt): task3 [IMG:...] placeholder rule for per-subsection images"
```

---

## Task 8: SKILL.md — Task 3.5 流程 + 配图质量标准

**Files:**
- Modify: `SKILL.md`

- [ ] **Step 1: 在质量标准表追加配图条目**

找到 `## 0. 支付级质量标准` 表格末尾，追加行：

```markdown
| 17 | **子节配图** | 每个子节（`### N.x`）配一张与正文契合的图，图片下载到 `reports/{LANG}/assets/`，引用相对路径。无合适图则该子节无图（不强制） |
```

- [ ] **Step 2: 在主流程插入 Task 3.5 描述**

找到 Task3 与 Task4 之间的流程描述处，插入：

```markdown
 4. ══ Task 3.5 — Image Curation（主 agent 执行） ══

    前置：Task3 已写出各 chapter-N.md，含 `[IMG:...]` 占位标记。

    → Step 1 — 下载候选图并生成校验清单
      python {TOOLSDIR}/dr_tools.py curate-images \
        --chapters-dir {TMPDIR}/chapters/ \
        --assets-dir {SKILLDIR}/reports/{LANG}/assets/ \
        --verify {TMPDIR}/images-to-verify.json

    → Step 2 — 主 agent 多模态识图校验
      逐条读取 {TMPDIR}/images-to-verify.json 中的项：
      - 用 view_image 读取每个 candidate 的 local_path
      - 比对该子节 text_snippet，判断图片是否与正文内容契合
      - 契合 → 记录 chosen_local_path；不契合 → 试下一个候选
      - 全部候选都不契合 → chosen_local_path 留空（该子节无图）
      - 无多模态能力 → 直接采用首选候选（降级，在 manifest 标注 degraded）
      输出 {TMPDIR}/images-verified.json（结构同 to-verify，每项加 chosen_local_path 字段）

    → Step 3 — 注入图片或删除占位
      python {TOOLSDIR}/dr_tools.py apply-images \
        --chapters-dir {TMPDIR}/chapters/ \
        --verified {TMPDIR}/images-verified.json \
        --assets-base {SKILLDIR}/reports/{LANG}/assets/

    → 容错：任一步失败 → 跳过配图，报告照常进入 Task4
```

- [ ] **Step 3: Commit**

```bash
git add SKILL.md
git commit -m "feat(skill): add Task 3.5 image curation flow + image quality standard"
```

---

## Task 9: 端到端验证

**Files:**
- 无新文件

- [ ] **Step 1: 运行全部单测**

Run: `python -m unittest discover -s tests -v`
Expected: 全部 PASS

- [ ] **Step 2: 三个新子命令 help 检查**

```bash
python tools/dr_tools.py extract-images --help
python tools/dr_tools.py curate-images --help
python tools/dr_tools.py apply-images --help
```
Expected: 三个均输出 usage 无报错。

- [ ] **Step 3: JSON 合法性复检**

```bash
python -c "import json; json.load(open('sources.json',encoding='utf-8')); print('sources ok')"
```
Expected: `sources ok`

- [ ] **Step 4: （可选）端到端冒烟**

跑一次 `/research` quick 模式中文主题（如"中国新能源汽车市场"），检查：
- `reports/zh/assets/` 下有图片文件
- 报告 `.md` 中有 `![...](assets/...)` 引用
- task2 manifest 的 `search_layer_trace.layer3_sources_json` 含 `weixin_sogou`（或 graceful skip 记录）

若因环境无 Scrapling/SearXNG 跳过，记录为已知降级，不阻塞合并。

- [ ] **Step 5: 最终 Commit（如有冒烟修复）**

```bash
git add -A
git commit -m "test: e2e verification for images + weixin source"
```

---

## Self-Review 记录

- **Spec coverage**: 设计文档 A（微信源）→ Task 1+6；B（图片采集）→ Task 2+6；C（占位）→ Task 7；D（校验落地）→ Task 3+4+8；容错 → Task 8 Step 2 降级说明 + Task 6 硬规则。全覆盖。
- **Placeholder scan**: 无 TBD/TODO；每步含完整代码或命令。
- **Type consistency**: `extract_images`/`curate_images`/`apply_images` 函数名、`images[]`/`images-to-verify.json`/`images-verified.json`/`chosen_local_path` 字段名在所有 Task 中一致。`fetch` 字段名 sources.json 与 task2 prompt 一致。
