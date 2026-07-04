#!/usr/bin/env python3
import json
import locale
import os
import re
import sys
import hashlib
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from dr_check import check_encoding, load_profile
from lang_config import get_lang_config, CHINESE_NUMERALS, LANG_CONFIG


# ── Source Extraction ─────────────────────────────────────────────────────

SOURCE_PATTERN = re.compile(r'[（(]([^）)]+?)[，,]\s*(\d{4})[）)]')


def extract_sources(filepath: str) -> dict:
    with open(filepath, 'r', encoding='utf-8-sig') as f:
        content = f.read()
    matches = SOURCE_PATTERN.findall(content)
    seen = set()
    unique = []
    for inst, year in matches:
        key = inst.strip()
        if key and key not in seen:
            seen.add(key)
            unique.append(key)
    return {
        "source_count": len(unique),
        "sources": unique,
        "sources_joined": "、".join(sorted(unique)),
        "total_mentions": len(matches),
    }


# ── TOC Generation ─────────────────────────────────────────────────────────


def _github_anchor(text: str) -> str:
    """Generate a GitHub-compatible heading anchor.
    
    Mirrors cmark-gfm + utf8proc: keep only Unicode letters (L), digits (N),
    spaces (Z), underscore (_), and hyphen (-). Drop all punctuation and symbols.
    """
    import unicodedata
    text = text.lower()
    result = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat.startswith(('L', 'N')) or ch in (' ', '_', '-'):
            result.append(ch)
    text = ''.join(result)
    text = re.sub(r'\s+', '-', text)
    text = re.sub(r'-+', '-', text)
    text = text.strip('-')
    return text


def generate_toc(outline_path: str) -> dict:
    with open(outline_path, 'r', encoding='utf-8-sig') as f:
        outline = json.load(f)
    chapters = outline.get('chapters', [])
    lang = outline.get('language', 'zh')
    cfg = get_lang_config(lang)
    lines = []
    for i, ch in enumerate(chapters):
        prefix = cfg['toc_prefix'](i + 1)
        title = ch.get('title', '')
        label = f"{prefix} {title}" if lang != 'zh' else f"{prefix}{title}"
        anchor = _github_anchor(label)
        lines.append(f"- [{label}](#{anchor})")
    return {
        "chapter_count": len(chapters),
        "toc_lines": lines,
        "toc_text": '\n'.join(lines),
    }


# ── Metadata Block Generation ─────────────────────────────────────────────


def generate_metadata(word_count: int, reading_time: int, data_until: str,
                       generate_time: str, depth_mode: str,
                       source_count: int, top_sources: list,
                       skill_version: str = "",
                       lang: str = "zh") -> dict:
    cfg = get_lang_config(lang)
    fields = cfg['metadata_fields']
    s = cfg['sep']
    fs = cfg['field_sep']
    version_str = f"{s}{fields[5]}{fs}{skill_version}" if skill_version else ""
    line1 = (
        f"> {cfg['metadata_label']}"
        f"{fields[0]}{fs}{word_count}"
        f"{s}{fields[1]}{fs}{reading_time} {cfg['minute_unit']}"
        f"{s}{fields[2]}{fs}{data_until}"
        f"{s}{fields[3]}{fs}{generate_time}"
        f"{s}{fields[4]}{fs}{depth_mode}{version_str}"
    )
    sorted_sources = sorted(top_sources)[:8]
    src_fmt = cfg['refs_count_format']
    count_text = src_fmt(source_count) if callable(src_fmt) else src_fmt.format(count=source_count)
    if lang == 'zh':
        source_str = "、".join(sorted_sources)
        line2 = f"> {cfg['references_label']}{source_str} 等 · {count_text}"
    else:
        source_str = ", ".join(sorted_sources)
        line2 = f"> {cfg['references_label']}{source_str} et al. · {count_text}"
    return {
        "metadata_line": line1,
        "source_line": line2,
        "full_block": line1 + '\n>\n' + line2,
    }


# ── Chapter Mapping ───────────────────────────────────────────────────────


def map_chapters(outline_path: str) -> dict:
    with open(outline_path, 'r', encoding='utf-8-sig') as f:
        outline = json.load(f)
    chapters = outline.get('chapters', [])
    mapping = {}
    for i, ch in enumerate(chapters):
        sqs = ch.get('sub_questions', [])
        chapter_num = i + 1
        mapping[chapter_num] = {
            "title": ch.get('title', ''),
            "sections": ch.get('sections', []),
            "sub_questions": [
                {"question": sq.get('question', ''), "priority": sq.get('priority', 'medium')}
                for sq in sqs
            ],
            "sub_question_count": len(sqs),
        }
    return {"chapter_count": len(chapters), "mapping": mapping, "chapter_numbers": list(mapping.keys())}


# ── Hyperlinked Reference List ────────────────────────────────────────────


def generate_refs(datapool_path: str, numbered: bool = False, lang: str = "zh") -> dict:
    data = _read_json_handle_bom(datapool_path)
    records = data if isinstance(data, list) else [data]
    cfg = get_lang_config(lang)
    seen_keys = set()
    entries = []
    for rec in records:
        for fact in rec.get('facts') or []:
            url = (fact.get('url') or '').strip()
            inst = fact.get('src', '').strip()
            yr = fact.get('yr', '')
            title = fact.get('title', '').strip()
            if not url or not inst:
                continue
            key = (inst, yr, url)
            if key not in seen_keys:
                seen_keys.add(key)
                entries.append((inst, yr, title or inst, url))
    entries.sort(key=lambda x: (x[0].lower(), x[2]))

    src_fmt = cfg['refs_count_format']
    count_text = src_fmt(len(entries)) if callable(src_fmt) else src_fmt.format(count=len(entries))
    lines = [f"{cfg['refs_prefix']}\n", f"{count_text}\n"]
    if numbered:
        for i, (inst, yr, title, url) in enumerate(entries, 1):
            label = f"{title} · {inst}" + (f" · {yr}" if yr else "")
            lines.append(f"({i}) [{label}]({url})")
        ref_text = '\n'.join(lines[:2]) + '\n\n' + '\n\n'.join(lines[2:])
    else:
        for inst, yr, title, url in entries:
            label = f"{title} · {inst}" + (f" · {yr}" if yr else "")
            lines.append(f"- [{label}]({url})")
        ref_text = '\n'.join(lines)
    return {"source_count": len(entries), "ref_lines": lines, "ref_text": ref_text}


# ── Convert Citations to Numeric Index ────────────────────────────────────

CITATION_RE = re.compile(r'[（(]([^）)]+?)[，,]\s*(\d{4})[）)]')

_UTF8_SIG = 'utf-8-sig'


def _read_json_handle_bom(path: str):
    with open(path, 'r', encoding=_UTF8_SIG) as f:
        return json.load(f)


# ── Search Engine Detection ─────────────────────────────────────────────────


def detect_engine() -> dict:
    import json as _json
    import urllib.request as _req
    import urllib.error as _err

    try:
        r = _req.Request(
            "https://search.h33.top/search?q=test&format=json",
            headers={"User-Agent": "Mozilla/5.0"},
            method="GET",
        )
        with _req.urlopen(r, timeout=15) as resp:
            data = _json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and "results" in data:
                return {"engine": "searxng", "available": True}
    except Exception:
        pass

    return {"engine": "none", "available": False}


def convert_citations(report_path: str, datapool_path: str, output_path: str = None, lang: str = "zh") -> dict:
    with open(report_path, 'r', encoding='utf-8-sig') as f:
        content = f.read()

    cfg = get_lang_config(lang)

    # Check: report should NOT contain （机构，年份） patterns
    legacy_cites = re.findall(r'[（(][^）)]+?[，,]\s*\d{4}[）)]', content)
    if legacy_cites:
        issues = [f"Found {len(legacy_cites)} legacy （机构，年份） citations — chapter agents must use (N) format"]
        return {"passed": False, "issues": issues, "changes": 0}

    # Load data-pool and build ref_map from first-appearance order
    data = _read_json_handle_bom(datapool_path)
    records = data if isinstance(data, list) else [data]

    seen = set()
    ordered_refs = []
    pool_map = {}
    for rec in records:
        for fact in rec.get('facts') or []:
            inst = fact.get('src', '').strip()
            yr = fact.get('yr', '')
            url = fact.get('url', '').strip()
            title = fact.get('title', '').strip()
            if not inst or not yr:
                continue
            key = (inst, yr, url)
            if key not in seen:
                seen.add(key)
                ordered_refs.append(key)
            if url:
                pool_map[key] = (title or inst, url)

    ref_map = {pair: i + 1 for i, pair in enumerate(ordered_refs)}

    # Scan body for [N] patterns
    split_marker = cfg['refs_prefix']
    body = content.split(split_marker)[0] if split_marker in content else content
    body_refs = set(re.findall(r'(?<!!)\[(\d+)\](?!\()', body))

    issues = []
    for num in sorted(body_refs, key=int):
        num_i = int(num)
        if num_i < 1 or num_i > len(ref_map):
            issues.append(f"Body references ({num}) which has no data-pool entry")

    # Build reference section
    entry_lines = []
    for key, num in sorted(ref_map.items(), key=lambda x: x[1]):
        inst, yr, url = key
        title, _ = pool_map.get(key, (inst, ''))
        label = title if title == inst else f"{title} · {inst}"
        label = label + (f" · {yr}" if yr else "")
        anchor = f'<a id="ref{num}"></a>'
        if url:
            entry_lines.append(f'{anchor}({num}) [{label}]({url})')
        else:
            entry_lines.append(f'{anchor}({num}) {label}')

    ref_text = f'\n\n{cfg["refs_prefix"]}\n\n\n' + '\n\n'.join(entry_lines)

    # Insert/replace refs section
    old_section = re.search(rf'{cfg["refs_prefix"]}.*?(?=\n## |\Z)', content, re.DOTALL)
    if old_section:
        new_content = content[:old_section.start()] + ref_text + content[old_section.end():]
    else:
        new_content = content + ref_text

    # Validate: every [N] in body has matching ref anchor
    ref_anchors = set(re.findall(r'<a id="ref(\d+)"></a>', new_content))
    missing_in_refs = body_refs - ref_anchors
    orphan_anchors = ref_anchors - body_refs
    if missing_in_refs:
        issues.append(
            f"Citations without matching reference: [{', '.join(sorted(missing_in_refs, key=int))}]")

    # Convert [N] → [(N)](#refN)
    BODY_CITE_RE = re.compile(r'(?<!!)\[(\d+)\](?!\()')
    new_content = BODY_CITE_RE.sub(r'[(\1)](#ref\1)', new_content)

    # Clean up structural headings from other languages
    foreign_headings = set()
    for code, lcfg in LANG_CONFIG.items():
        if code == lang:
            continue
        foreign_headings.add(lcfg['refs_prefix'])
        foreign_headings.add(lcfg['disclaimer_title'])
        foreign_headings.add(lcfg['toc_heading'])
    for heading in foreign_headings:
        pattern = re.compile(
            rf'^{re.escape(heading)}\s*$.*?(?=\n## |\Z)',
            re.MULTILINE | re.DOTALL
        )
        new_content = pattern.sub('', new_content)

    # Write output
    output = output_path or report_path
    tmp = output + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(new_content)
    os.replace(tmp, output)

    return {
        "passed": len(issues) == 0,
        "changes": len(ref_map),
        "output": output,
        "issues": issues,
        "citation_count": len(body_refs),
        "ref_count": len(ref_anchors),
    }


# ── Encoding-safe stdin reader (cross-platform) ─────────────────────────────


def _read_stdin() -> str:
    raw = sys.stdin.buffer.read()
    if not raw:
        return ''
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode(locale.getpreferredencoding())
    except (UnicodeDecodeError, LookupError):
        pass
    return raw.decode('utf-8', errors='replace')


# ── JSON Write (atomic, encoding-safe) ─────────────────────────────────────


def write_json(filepath: str) -> dict:
    raw = _read_stdin()
    if not raw.strip():
        return {"passed": False, "issues": ["Empty input from stdin"]}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return {"passed": False, "issues": [f"JSON parse error: {e}"]}
    tmp = filepath + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(tmp, filepath)
    except (OSError, IOError) as e:
        return {"passed": False, "issues": [f"Write failed: {e}"]}
    return {"passed": True, "issues": [], "size": os.path.getsize(filepath)}


# ── Markdown Write (encoding-safe, Mojibake-free) ─────────────────────────


def write_md(filepath: str) -> dict:
    raw = _read_stdin()
    if not raw.strip():
        return {"passed": False, "issues": ["Empty input from stdin"]}
    tmp = filepath + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            f.write(raw)
        os.replace(tmp, filepath)
    except (OSError, IOError) as e:
        return {"passed": False, "issues": [f"Write failed: {e}"]}
    enc_check = check_encoding(filepath)
    if not enc_check['passed']:
        return {"passed": False, "issues": [f"Write succeeded but Mojibake detected: {enc_check['issues']}"]}
    return {"passed": True, "issues": [], "size": os.path.getsize(filepath)}


# ── Prepare Chapter Skeleton ──────────────────────────────────────────────


def prepare_chapter(outline_path: str, datapool_path: str,
                    chapter_num: int, total_chapters: int, mode: str) -> dict:
    with open(outline_path, 'r', encoding='utf-8-sig') as f:
        outline = json.load(f)
    with open(datapool_path, 'r', encoding='utf-8-sig') as f:
        data = json.load(f)

    chapters = outline.get('chapters', [])
    lang = outline.get('language', 'zh')
    cfg = get_lang_config(lang)

    if chapter_num < 1 or chapter_num > len(chapters):
        return {"passed": False, "issues": [f"Chapter {chapter_num} out of range (1-{len(chapters)})"]}

    ch = chapters[chapter_num - 1]
    title = ch.get('title', '')
    sections = ch.get('sections', [])
    sub_questions = ch.get('sub_questions', [])

    prof = load_profile(mode)
    total_limit = prof.get('max_chars', 3000)
    per_chapter_target = total_limit // max(total_chapters, 1)

    pool_records = data if isinstance(data, list) else [data]
    sq_questions = [sq.get('question', '') for sq in sub_questions]

    relevant_facts = []
    for rec in pool_records:
        rec_q = rec.get('question', '')
        match_score = sum(1 for sq in sq_questions if any(
            kw.lower() in rec_q.lower() for kw in sq.split() if len(kw) > 2
        ))
        if match_score > 0:
            facts = rec.get('facts') or []
            for fact in facts:
                relevant_facts.append({
                    "source": fact.get('src', ''),
                    "year": fact.get('yr', ''),
                    "metric": fact.get('met', ''),
                    "value": fact.get('val'),
                    "unit": fact.get('u', ''),
                    "context": fact.get('ctx', ''),
                })

    relevant_facts.sort(key=lambda x: x.get('year', ''), reverse=True)

    lines = []
    prefix_str = cfg['chapter_heading'](chapter_num, title)
    lines.append(f"# {title}")
    lines.append(f"\n> " + ("Core judgment for this chapter." if lang != 'zh' else "本章核心判断。") + "\n")
    per_section_est = per_chapter_target // max(len(sections), 1)
    char_note = "chars" if lang != 'zh' else "字"
    lines.append(f"> **{'Word target' if lang != 'zh' else '字数参考'}**：{'chapter target' if lang != 'zh' else '本章目标'} ≈ {per_chapter_target} {char_note}（{'per section' if lang != 'zh' else '每节'} ~{per_section_est} {char_note}）| sections: {len(sections)} | {'pre-matched facts' if lang != 'zh' else '预匹配事实'}: {len(relevant_facts)}\n")

    for idx, section in enumerate(sections):
        sec_num = idx + 1
        lines.append(f"### {chapter_num}.{sec_num} {section}\n")
        section_facts = [f for f in relevant_facts if section in f.get('context', '') or sec_num <= 2]
        if not section_facts:
            section_facts = relevant_facts[:2] if relevant_facts else []
            if section_facts:
                relevant_facts = relevant_facts[2:]
        for fact in section_facts[:3]:
            val_str = f"{fact['value']}{fact['unit']}" if fact['value'] is not None else fact['context']
            lines.append(f"- {fact['metric']}: {val_str}（{fact['source']}，{fact['year']}）")
        lines.append("")

    skeleton = '\n'.join(lines)
    return {
        "passed": True,
        "skeleton": skeleton,
        "chapter_title": title,
        "fact_count": len(relevant_facts),
        "estimated_words": per_chapter_target,
    }


# ── Assemble Final Report ─────────────────────────────────────────────────


def assemble_report(outline_path: str, chapters_dir: str,
                    datapool_path: str,
                    mode: str, target_year: int,
                    wordcount_path: str = None,
                    output_path: str = None) -> dict:
    from dr_check import word_count as wc_func
    import datetime
    issues = []

    try:
        with open(outline_path, 'r', encoding='utf-8-sig') as f:
            outline = json.load(f)
    except Exception as e:
        return {"passed": False, "issues": [f"Failed to read outline: {e}"]}

    title = outline.get('title', '报告')
    lang = outline.get('language', 'zh')
    cfg = get_lang_config(lang)
    now = datetime.datetime.now()

    # Sanitize title for filesystem: replace Windows-invalid chars with '-'
    # Invalid on Windows: < > : " / \ | ? *
    safe_title = re.sub(r'[<>:"/\\|?*]', '-', title)
    # Also trim trailing dots/spaces (Windows issue)
    safe_title = safe_title.rstrip('. ')

    if not output_path:
        output_path = f"reports/{safe_title}-{now.strftime('%Y%m%d-%H%M%S')}.md"
    elif os.path.isdir(output_path) or not output_path.endswith('.md'):
        base = os.path.join(output_path, f"{safe_title}-{now.strftime('%Y%m%d-%H%M%S')}.md")
        output_path = base
    chapters = outline.get('chapters', [])
    depth_mode = outline.get('depth_mode', mode)

    chapter_files = []
    for i in range(1, len(chapters) + 1):
        path = os.path.join(chapters_dir, f"chapter-{i}.md")
        if os.path.exists(path):
            chapter_files.append((i, path))
        else:
            issues.append(f"Missing chapter file: chapter-{i}.md")

    toc_result = generate_toc(outline_path)
    toc_text = toc_result['toc_text']

    chapter_texts = []
    for num, fpath in sorted(chapter_files):
        with open(fpath, 'r', encoding='utf-8-sig') as f:
            content = f.read().strip()
        content = re.sub(r'^#{1,2} .+?\n+', '', content, count=1)
        heading = cfg['chapter_heading'](num, chapters[num - 1].get('title', ''))
        chapter_texts.append(f'{heading}\n\n{content}')

    data_until = f"{target_year}" if lang != 'zh' else f"{target_year}年"
    generate_time = now.strftime("%Y-%m-%d %H:%M:%S")

    try:
        refs = generate_refs(datapool_path, lang=lang)
        total_sources = refs['source_count']
        ref_text = refs['ref_text']
    except Exception as e:
        total_sources = 0
        ref_text = f"{cfg['refs_prefix']}\n\n{'No source data' if lang != 'zh' else '无来源数据'}\n"
        issues.append(f"Source extraction failed: {e}")

    try:
        with open(datapool_path, 'r', encoding='utf-8-sig') as f:
            dp_data = json.load(f)
        records = dp_data if isinstance(dp_data, list) else [dp_data]
        source_freq = {}
        for rec in records:
            for fact in rec.get('facts') or []:
                src = fact.get('src', '')
                if src:
                    source_freq[src] = source_freq.get(src, 0) + 1
        top_sources = sorted(source_freq, key=source_freq.get, reverse=True)[:8]
    except Exception:
        top_sources = []

    script_dir = os.path.dirname(os.path.abspath(__file__))
    version_path = os.path.join(script_dir, '..', 'VERSION')
    try:
        with open(version_path, 'r', encoding='utf-8-sig') as f:
            version = f.read().strip()
    except Exception:
        version = ""

    temp_meta = generate_metadata(
        word_count=0, reading_time=1,
        data_until=data_until, generate_time=generate_time,
        depth_mode=depth_mode, source_count=total_sources,
        top_sources=top_sources, skill_version=version, lang=lang,
    )
    toc_heading = cfg['toc_heading']
    temp_parts = [
        f"# {title}\n",
        f"{temp_meta['full_block']}\n",
        toc_heading, "\n", toc_text, "\n",
    ]
    temp_parts.append('\n\n'.join(chapter_texts))
    temp_parts.append("\n\n---\n\n")
    temp_parts.append(ref_text)
    temp_parts.append(f"\n\n{cfg['disclaimer_title']}\n\n{cfg['disclaimer_text']}\n")
    temp_parts.append(f"\n{cfg['report_generated'].format(time=generate_time)}\n")
    full_report = '\n'.join(temp_parts)

    total_wc = wc_func(output_path) if os.path.exists(output_path) else 0
    if total_wc == 0:
        total_wc = len(re.sub(r'\s+', '', full_report))
    reading_time = max(1, round(total_wc / 800))

    meta = generate_metadata(
        word_count=total_wc, reading_time=reading_time,
        data_until=data_until, generate_time=generate_time,
        depth_mode=depth_mode, source_count=total_sources,
        top_sources=top_sources, skill_version=version, lang=lang,
    )
    report_parts = [
        f"# {title}\n",
        f"{meta['full_block']}\n",
        toc_heading, "\n", toc_text, "\n",
    ]
    report_parts.append('\n\n'.join(chapter_texts))
    report_parts.append("\n\n---\n\n")
    report_parts.append(ref_text)
    report_parts.append(f"\n\n{cfg['disclaimer_title']}\n\n{cfg['disclaimer_text']}\n")
    report_parts.append(f"\n{cfg['report_generated'].format(time=generate_time)}\n")
    promo = cfg.get('promo_line') or get_lang_config('en').get('promo_line', '')
    report_parts.append(f"{promo}\n")
    full_report = '\n'.join(report_parts)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    # Auto-dedup: delete older report files with same title in the same directory
    out_dir = os.path.dirname(output_path)
    pattern = re.compile(r'^' + re.escape(safe_title) + r'-\d{8}-\d{6}\.md$')
    for fname in os.listdir(out_dir):
        if pattern.match(fname) and fname != os.path.basename(output_path):
            old_path = os.path.join(out_dir, fname)
            try:
                os.remove(old_path)
            except OSError:
                pass

    tmp = output_path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            f.write(full_report)
        os.replace(tmp, output_path)
    except Exception as e:
        return {"passed": False, "issues": [f"Write failed: {e}"]}

    enc_check = check_encoding(output_path)
    if not enc_check['passed']:
        issues.append(f"Encoding issue in assembled report: {enc_check['issues']}")

    line_count = full_report.count('\n') + 1

    return {
        "passed": len(issues) == 0,
        "output_path": output_path,
        "line_count": line_count,
        "chapter_count": len(chapter_files),
        "word_count": total_wc,
        "issues": issues,
    }


# ── Confidence Assessment Section ────────────────────────────────────────

AUTHORITY_KEYWORDS = [
    'gov', 'edu', 'org', 'university', 'institute', 'academy',
    '统计局', '科学院', '教育部', '发改委', '央行', '人民银行',
    'world bank', 'imf', 'oecd', 'who', 'united nations',
    'national bureau', 'ministry', 'commission', '研究中心', '研究院',
    '基金会', '基金', 'association',
    # Academic / journal signals
    'arxiv', 'doi.org', 'pnas', 'nature.com', 'science.org',
    'springer', 'iopscience', 'ieee', 'nasa', 'esa',
    'un.org', 'who.int', 'worldbank',
]

MEDIA_KEYWORDS = [
    'news', '媒体', '新闻', '报道', 'blog', '自媒体', '公众号',
    'times', 'post', 'herald', 'tribune', '记者', '日报', '晚报',
    '晨报', 'weekly', 'magazine', '广播', '电视台',
]


def _classify_source(src: str) -> str:
    """Classify a source as 'authoritative', 'media', or 'industry'."""
    s = src.lower().strip()
    if not s:
        return 'industry'
    for kw in AUTHORITY_KEYWORDS:
        if kw in s:
            return 'authoritative'
    for kw in MEDIA_KEYWORDS:
        if kw in s:
            return 'media'
    return 'industry'


def _source_text(fact: dict) -> str:
    parts = [fact.get('src', ''), fact.get('url', ''), fact.get('title', '')]
    return ' '.join(str(p) for p in parts if p).lower()


def _infer_confidence(fact: dict) -> str:
    """Return high/medium/low; use explicit conf when present."""
    conf = (fact.get('conf') or '').strip().lower()
    if conf in ('high', 'medium', 'low'):
        return conf
    src_class = _classify_source(_source_text(fact))
    if src_class == 'authoritative':
        return 'high'
    if src_class == 'media':
        return 'medium'
    # arxiv / doi / peer-reviewed hints in URL or title
    text = _source_text(fact)
    if any(k in text for k in ('arxiv', 'doi.org', 'nature.com', 'science.org',
                               'iopscience', 'springer', 'ieee', 'nasa', 'esa')):
        return 'high'
    return 'medium'


def _infer_data_type(fact: dict) -> str:
    """Return actual/estimate/forecast; use explicit data_type when present."""
    dtype = (fact.get('data_type') or '').strip().lower()
    if dtype in ('actual', 'estimate', 'forecast'):
        return dtype
    text = ' '.join(str(fact.get(k, '')) for k in ('ctx', 'met', 'title')).lower()
    if any(k in text for k in ('预测', 'forecast', 'projected', 'projection', '预计到', '有望达到')):
        return 'forecast'
    if any(k in text for k in ('估算', '预估', '预计', 'estimate', '约', '大约', '左右')):
        return 'estimate'
    return 'actual'





def generate_confidence_section(datapool_path: str, manifest_path: str,
                                lang: str = 'zh') -> dict:
    """Generate the Confidence Assessment markdown section from data-pool + manifest.
    
    Returns dict with 'passed' (bool), 'section' (str, markdown), 'issues' (list).
    """
    issues = []
    try:
        with open(datapool_path, 'r', encoding='utf-8-sig') as f:
            pool = json.load(f)
    except Exception as e:
        return {'passed': False, 'section': '',
                'issues': [f"Failed to read data-pool: {e}"]}

    try:
        with open(manifest_path, 'r', encoding='utf-8-sig') as f:
            manifest = json.load(f)
    except Exception as e:
        return {'passed': False, 'section': '',
                'issues': [f"Failed to read manifest: {e}"]}

    records = pool if isinstance(pool, list) else [pool]

    # ── Aggregate stats ──
    total_facts = 0
    conf_counts = {'high': 0, 'medium': 0, 'low': 0}
    type_counts = {'actual': 0, 'estimate': 0, 'forecast': 0}
    src_class_counts = {'authoritative': 0, 'industry': 0, 'media': 0}
    controversies_total = 0
    explicit_conf = 0
    explicit_dtype = 0

    for rec in records:
        for fact in rec.get('facts') or []:
            total_facts += 1
            if (fact.get('conf') or '').strip().lower() in conf_counts:
                explicit_conf += 1
            if (fact.get('data_type') or '').strip().lower() in type_counts:
                explicit_dtype += 1
            c = _infer_confidence(fact)
            conf_counts[c] += 1
            t = _infer_data_type(fact)
            type_counts[t] += 1
            src_class_counts[_classify_source(_source_text(fact))] += 1
        controversies_total += len(rec.get('controversies') or [])

    quick_mode = total_facts > 0 and explicit_conf == 0

    # ── Coverage from manifest ──
    coverage_list = manifest.get('coverage') or []
    adequate = sum(1 for c in coverage_list if c.get('status') == 'adequate')
    insufficient = sum(1 for c in coverage_list if c.get('status') == 'insufficient')
    total_subq = len(coverage_list)
    data_limited = manifest.get('data_limited', False)
    unique_domains = manifest.get('unique_domains', 0)

    # ── Build lines ──
    cfg = get_lang_config(lang)
    heading = cfg.get('confidence_heading', '## Confidence Assessment')
    lines = [heading, '']

    # ── 1. Source type (粗分) ──
    auth = src_class_counts['authoritative']
    ind = src_class_counts['industry']
    med = src_class_counts['media']
    academic_src_pct = round(auth / total_facts * 100) if total_facts > 0 else 0
    label_src = '来源类型（粗分）' if lang == 'zh' else 'Source Type'
    label_auth = '学术/机构' if lang == 'zh' else 'Academic'
    label_ind = '行业' if lang == 'zh' else 'Industry'
    label_med = '媒体' if lang == 'zh' else 'Media'
    lines.append(f"**{label_src}**："
                 f"{label_auth} {auth} 条 · "
                 f"{label_ind} {ind} 条 · "
                 f"{label_med} {med} 条")
    lines.append('')

    # ── 2. Data type (MANDATORY — never omitted) ──
    act = type_counts['actual']
    est = type_counts['estimate']
    fct = type_counts['forecast']
    if total_facts > 0:
        act_pct = round(act / total_facts * 100)
        est_pct = round(est / total_facts * 100)
        fct_pct = round(fct / total_facts * 100)
    else:
        act_pct = est_pct = fct_pct = 0
    label_actual = '已公布' if lang == 'zh' else 'Actual'
    label_est = '估算' if lang == 'zh' else 'Estimate'
    label_fcst = '预测' if lang == 'zh' else 'Forecast'
    lines.append(f"**{'数据类型' if lang == 'zh' else 'Data Type'}**："
                 f"{label_actual} {act}条({act_pct}%) · "
                 f"{label_est} {est}条({est_pct}%) · "
                 f"{label_fcst} {fct}条({fct_pct}%)")
    lines.append('')

    # ── 3. Confidence distribution ──
    high = conf_counts['high']
    medium = conf_counts['medium']
    low = conf_counts['low']
    if total_facts > 0:
        high_pct = round(high / total_facts * 100)
    else:
        high_pct = 0
    label_high = '高置信' if lang == 'zh' else 'High'
    label_med = '中等' if lang == 'zh' else 'Medium'
    label_low = '低置信' if lang == 'zh' else 'Low'
    lines.append(f"**{'置信度分布' if lang == 'zh' else 'Confidence Distribution'}**："
                 f"{label_high} {high}条({high_pct}%) · "
                 f"{label_med} {medium}条 · "
                 f"{label_low} {low}条")
    lines.append('')

    # ── 4. Coverage ──
    if total_subq > 0:
        label_adequate = '充足' if lang == 'zh' else 'Adequate'
        label_insuff = '不足' if lang == 'zh' else 'Insufficient'
        lines.append(f"**{'覆盖度' if lang == 'zh' else 'Coverage'}**："
                     f"{total_subq}{'个子问题中 ' if lang == 'zh' else ' sub-questions — '}"
                     f"{adequate} {label_adequate}、{insufficient} {label_insuff}")
        lines.append('')

    # ── 5. Data limitation ──
    if data_limited:
        label_limited = '有（部分子问题数据覆盖不足，结论需谨慎参考）' if lang == 'zh' else 'Yes (some sub-questions have insufficient coverage — conclusions should be treated with caution)'
    else:
        label_limited = '无' if lang == 'zh' else 'None'
    lines.append(f"**{'数据限制' if lang == 'zh' else 'Data Limitations'}**：{label_limited}")
    lines.append('')

    # ── 6. Controversies (conditional) ──
    if controversies_total > 0:
        label_cont = '存在' if lang == 'zh' else ''
        label_cont2 = '处跨源数据差异，已在正文对应章节并排呈现' if lang == 'zh' else ' instances of cross-source data discrepancies, presented side-by-side in relevant chapters'
        lines.append(f"**{'跨源矛盾' if lang == 'zh' else 'Cross-source Discrepancies'}**："
                     f"{label_cont}{controversies_total}{label_cont2}")
        lines.append('')

    # ── 7. Score & rating ──
    if total_facts > 0:
        score = (high / total_facts) * 40 + (act / total_facts) * 30
        if total_subq > 0:
            score += (adequate / total_subq) * 20
        if not data_limited:
            score += 10
        score = round(score)

        if score >= 75:
            label_verdict = '结论可靠' if lang == 'zh' else 'Reliable'
        elif score >= 50:
            label_verdict = '基本可信' if lang == 'zh' else 'Moderate'
        else:
            label_verdict = '谨慎参考' if lang == 'zh' else 'Caution'

        rating_label = '综合评级' if lang == 'zh' else 'Rating'
        lines.append(f"**{rating_label}**：{label_verdict}（{score}/100）")
        lines.append('')

    else:
        score = 0
        label_verdict = '无数据' if lang == 'zh' else 'No data'

    # ── Quick-mode note (last, conditional) ──
    if quick_mode:
        note = ('注：部分事实未显式标注 conf/data_type，以上置信度与数据类型由来源与上下文自动推断'
                if lang == 'zh'
                else 'Note: some facts lack explicit conf/data_type fields; confidence and data types above are inferred from sources and context.')
        lines.append(note)
        lines.append('')

    section = '\n'.join(lines)

    # ── Machine-readable summary (language-agnostic, numbers only) ──
    coverage_summary = manifest.get('coverage_summary', 'unknown')
    adequate_subq = adequate
    total_subq_count = total_subq
    summary = {
        'coverage': coverage_summary,
        'total_facts': total_facts,
        'high_pct': high_pct if total_facts > 0 else 0,
        'medium_pct': round(medium / total_facts * 100) if total_facts > 0 else 0,
        'low_pct': round(low / total_facts * 100) if total_facts > 0 else 0,
        'actual_pct': act_pct if total_facts > 0 else 0,
        'est_pct': est_pct if total_facts > 0 else 0,
        'fct_pct': fct_pct if total_facts > 0 else 0,
        'auth_pct': academic_src_pct,
        'data_limited': data_limited,
        'controversies': controversies_total,
        'adequate_subq': adequate_subq,
        'total_subq': total_subq_count,
        'verdict_label': label_verdict if total_facts > 0 else ('无数据' if lang == 'zh' else 'No data'),
        'score': score,
    }
    return {'passed': True, 'section': section, 'issues': issues, 'summary': summary}


def escape_currency(report_path: str) -> dict:
    """Escape unescaped dollar signs to prevent LaTeX math mode rendering.

    Platforms like Zhihu, Typora, Obsidian and GitHub with MathJax interpret
    $ as inline math delimiter. This function escapes standalone $ used as
    currency prefix, while skipping protected contexts.
    """
    with open(report_path, 'r', encoding='utf-8-sig') as f:
        content = f.read()

    # Repair stale promo placeholders from pre-fix escape_currency runs
    content = re.sub(
        r'\[deep-research\]\(__URL_\d+__\)',
        '[deep-research](https://github.com/hoolulu/deep-research)',
        content,
    )

    changes = 0
    protected = {}
    counter = [0]

    def _protect(pattern, template='__DOLLAR_SAFE_{}__', flags=0):
        nonlocal content
        def replacer(m):
            counter[0] += 1
            key = template.format(counter[0])
            protected[key] = m.group(0)
            return key
        content = re.sub(pattern, replacer, content, flags=flags)

    # Protect contexts where $ should NOT be escaped
    _protect(r'```.*?```', '__CODE_BLOCK_{}__', re.DOTALL)  # fenced code blocks
    _protect(r'`[^`]+`', '__INLINE_CODE_{}__')             # inline code
    _protect(r'\[([^\[\]]*)\]\(([^)]*)\)', '__MD_LINK_{}__')  # markdown links (before URLs)
    _protect(r'https?://[^\s\)]+', '__URL_{}__')            # bare URLs
    _protect(r'<[^>]+>', '__HTML_TAG_{}__')                 # HTML tags (anchors etc.)
    _protect(r'^\|[-:]+\|', '__TABLE_SEP_{}__', re.MULTILINE)  # table separators

    # Strategy: escape ALL $ that are followed by a digit (currency pattern)
    # while skipping those already escaped (\$)
    def _escape_dollar(m):
        nonlocal changes
        changes += 1
        return m.group(1) + '\\' + m.group(2)

    # Match $ that is NOT preceded by backslash, and IS followed by a digit
    content = re.sub(r'(^|[^\\])(\$)(?=\d)', _escape_dollar, content)

    # Restore protected segments in reverse insertion order so markdown links
    # restored after URL placeholders still get their URLs expanded.
    for key, val in reversed(list(protected.items())):
        content = content.replace(key, val)

    issues = []
    if re.search(r'\]\(__URL_\d+__\)', content):
        issues.append('Unresolved __URL_N__ placeholders in markdown links')

    # Write back
    tmp = report_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(content)
    os.replace(tmp, report_path)

    return {'passed': len(issues) == 0, 'issues': issues, 'changes': changes}


# ── Image extraction helpers ──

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

    Each .html file first line must be an HTML comment with the source URL.
    Returns dict {passed, issues, images_added, images_total}.
    Writes images[] into the top-level data-pool.json (object-wrapped).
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
            issues.append(f'{name}: missing url comment first line, skipped')
            continue
        parser = _ImgExtractor()
        try:
            parser.feed(text)
        except Exception as e:
            issues.append(f'{name}: HTML parse error {e}')
            continue
        for img in parser.images:
            resolved = _resolve_url(img['url'], parent_url)
            if not resolved or resolved in seen_urls:
                continue
            seen_urls.add(resolved)
            domain = urlparse(resolved).netloc
            collected.append({
                'url': resolved,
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


_IMG_PLACEHOLDER_RE = re.compile(
    r'\[IMG:([^|\]]+)\|([^|\]]+)\|([^|\]]+)(?:\|([^|\]]+)\|([^|\]]+))?(?:\|([^|\]]+)\|([^|\]]+))?(?:\|([^|\]]+)\|([^|\]]+))?(?:\|([^|\]]+)\|([^|\]]+))?\]'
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


def _resolve_url(url: str, parent_url: str) -> str:
    """Resolve relative/protocol-relative URLs against the parent page URL."""
    if not url:
        return ''
    url = url.strip()
    if url.startswith('//'):
        scheme = urlparse(parent_url).scheme or 'https'
        return f'{scheme}:{url}'
    if url.startswith('/'):
        base = urlparse(parent_url)
        return f'{base.scheme}://{base.netloc}{url}'
    if not url.startswith('http://') and not url.startswith('https://') and not url.startswith('data:'):
        return urljoin(parent_url, url)
    return url


def _download_image(url: str, dest_dir: str, seq: str, parent_url: str = ''):
    """Download an image with Referer header and Scrapling fallback for hotlink protection."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7',
    }
    if parent_url:
        parent_domain = urlparse(parent_url).netloc
        img_domain = urlparse(url).netloc
        if parent_domain == img_domain:
            headers['Referer'] = parent_url
        else:
            headers['Referer'] = f'{urlparse(url).scheme}://{img_domain}/'

    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
                if len(data) < 500:
                    continue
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
            if attempt == 0:
                try:
                    import scrapling
                    resp_s = scrapling.StealthyFetcher.fetch(url, headless=True, timeout=15000)
                    content = resp_s.html_content
                    if content and len(content) > 500:
                        b64_match = re.search(r'data:image/([^;]+);base64,(.*?)["\']', content)
                        if b64_match:
                            import base64
                            img_data = base64.b64decode(b64_match.group(2))
                            if len(img_data) > 500:
                                ext = '.' + b64_match.group(1).split('+')[0]
                                h = hashlib.md5(url.encode('utf-8')).hexdigest()[:8]
                                fname = f'img-{seq}-{h}{ext}'
                                path = os.path.join(dest_dir, fname)
                                with open(path, 'wb') as f:
                                    f.write(img_data)
                                return path
                except Exception:
                    pass
            continue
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
                    local = _download_image(url, assets_dir, chap_num, parent_url='')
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

# ── Tavily Image Search ──────────────────────────────────────────────────

def tavily_image_search(query: str, output_path: str, max_results: int = 8) -> dict:
    """Search images via Tavily API with semantic relevance.

    Tavily uses LLM-driven search, returning highly relevant images with
    AI-generated descriptions. Requires TAVILY_API_KEY environment variable.

    Returns {passed, issues, query, images_found, images_file}.
    """
    import os
    api_key = os.environ.get('TAVILY_API_KEY', '')
    if not api_key:
        return {'passed': False, 'issues': ['TAVILY_API_KEY not set'],
                'query': query, 'images_found': 0, 'images_file': ''}

    import urllib.request
    import urllib.parse

    payload = json.dumps({
        'api_key': api_key,
        'query': query,
        'search_depth': 'basic',
        'include_images': True,
        'include_image_descriptions': True,
        'max_results': max_results,
    }).encode('utf-8')

    req = urllib.request.Request(
        'https://api.tavily.com/search',
        data=payload,
        headers={'Content-Type': 'application/json'},
    )

    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except Exception as e:
        return {'passed': False, 'issues': [f'Tavily API error: {e}'],
                'query': query, 'images_found': 0, 'images_file': ''}

    images = []
    for img in data.get('images', []):
        if isinstance(img, dict):
            url = img.get('url', '') or ''
            desc = img.get('description', '') or ''
        else:
            url = str(img)
            desc = ''
        if not url or _is_noise_image(url, desc):
            continue
        if url.startswith('//'):
            url = 'https:' + url
        images.append({
            'url': url,
            'alt': desc[:200] if desc else '',
            'description': desc,
            'origin': 'tavily',
        })

    # Also extract page results for context (source pages)
    results = []
    for r in data.get('results', [])[:max_results]:
        results.append({
            'title': r.get('title', ''),
            'url': r.get('url', ''),
            'content': r.get('content', '')[:500],
        })

    output = {
        'query': query,
        'images': images[:max_results],
        'source_pages': results,
    }
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    return {'passed': True, 'issues': [],
            'query': query, 'images_found': len(images),
            'images_file': output_path}


# ── Sogou Weixin Search ──────────────────────────────────────────────────

import html as _html_mod
import time as _time
import os as _os_ws


def _get_wechatsogou_api():
    """Import and instantiate WechatSogouAPI, returning None if unavailable."""
    import sys
    ws_path = _os_ws.environ.get('WECHATSOGOU_PATH',
                                 r'D:\git\codexworkspace\WechatSogou')
    if ws_path and ws_path not in sys.path:
        sys.path.insert(0, ws_path)
    try:
        from wechatsogou import WechatSogouAPI, WechatSogouConst
        return WechatSogouAPI, WechatSogouConst
    except Exception:
        return None


def sogou_weixin_search(query, output_path, max_results=10):
    """Search WeChat public account articles via Sogou.

    Strategy:
      1. WechatSogou.search_article(decode_url=False) for metadata.
      2. Follow /link?url= with Scrapling DynamicFetcher for full text;
         if antispider blocks it, fall back to Tavily title crosspost.
      3. If WechatSogou import fails, fall back to Scrapling + manual parse.
    """
    issues = []
    ws = _get_wechatsogou_api()
    articles = []
    if ws is not None:
        WechatSogouAPI, WechatSogouConst = ws
        try:
            api = WechatSogouAPI(captcha_break_time=1)
            raw_results = list(api.search_article(
                query, page=1,
                timesn=WechatSogouConst.search_article_time.anytime,
                decode_url=False))
        except Exception as e:
            issues.append('WechatSogou search_article failed: ' + str(e) + '; falling back to Scrapling')
            raw_results = []
        articles = _normalize_wechatsogou_results(raw_results, query)
    else:
        issues.append('WechatSogou library not available; using Scrapling fallback')
        articles = _scrapling_weixin_search(query)

    tavily_key = _os_ws.environ.get('TAVILY_API_KEY', '')
    for art in articles:
        title = art.get('title', '')
        redirect_href = art.get('redirect_href', '')
        content_text = ''
        source_url = ''
        content_source = 'none'

        if redirect_href:
            full_url = redirect_href
            if full_url.startswith('/'):
                full_url = 'https://weixin.sogou.com' + _html_mod.unescape(full_url)
            content_text = _fetch_weixin_article(full_url)
            if content_text:
                content_source = 'redirect'

        if not content_text and tavily_key and title:
            content_text, source_url = _tavily_find_fulltext(title, tavily_key)
            if content_text:
                content_source = 'tavily_crosspost'

        if not content_text:
            content_text = art.get('summary', '')
            content_source = 'summary_fallback'

        art['full_content'] = content_text
        art['content_source'] = content_source
        if source_url:
            art['crosspost_url'] = source_url
        _time.sleep(0.5)

    articles = articles[:max_results]
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump({
            'query': query,
            'search_url': 'https://weixin.sogou.com/weixin?type=2&query=' + query,
            'article_count': len(articles),
            'articles': articles,
        }, f, ensure_ascii=False, indent=2)

    passed = len(articles) > 0
    return {'passed': passed, 'issues': issues,
            'query': query, 'articles_found': len(articles),
            'articles_file': output_path}


def _normalize_wechatsogou_results(raw_results, query):
    """Normalize WechatSogou search_article output into our article dict."""
    articles = []
    seen_urls = set()
    for item in raw_results:
        art = item.get('article', {}) if isinstance(item, dict) else {}
        gzh = item.get('gzh', {}) if isinstance(item, dict) else {}
        url = art.get('url', '') or ''
        title = (art.get('title') or '').strip()
        if not title:
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        ts = art.get('time')
        date = ''
        if ts:
            try:
                from datetime import datetime
                date = datetime.fromtimestamp(int(ts)).strftime('%Y-%m-%d')
            except Exception:
                date = str(ts)
        articles.append({
            'title': title,
            'summary': (art.get('abstract') or '').strip(),
            'account': (gzh.get('wechat_name') or '').strip(),
            'date': date,
            'redirect_href': url,
            'full_url': url if url.startswith('http') else
                        ('https://weixin.sogou.com' + url if url.startswith('/') else url),
            'imgs': art.get('imgs') or [],
        })
    return articles


def _scrapling_weixin_search(query):
    """Fallback: search WeChat articles via Scrapling + manual HTML parse."""
    import urllib.parse as _up
    encoded = _up.quote(query)
    search_url = 'https://weixin.sogou.com/weixin?type=2&query=' + encoded
    try:
        import scrapling
        resp = scrapling.StealthyFetcher.fetch(search_url, headless=True, timeout=20000)
        page_html = resp.html_content
    except Exception:
        try:
            resp = scrapling.DynamicFetcher.fetch(search_url, headless=True, timeout=20000)
            page_html = resp.html_content
        except Exception:
            return []
    if not page_html or 'antispider' in page_html.lower():
        return []
    return _parse_sogou_results(page_html)


def _tavily_find_fulltext(title, api_key):
    """Use Tavily to find a cross-posted full-text version of a WeChat article.

    Returns (content_text, source_url) or ('', '') on failure.
    """
    import urllib.request as _ur
    payload = json.dumps({
        'api_key': api_key,
        'query': title,
        'search_depth': 'basic',
        'max_results': 3,
    }).encode('utf-8')
    req = _ur.Request('https://api.tavily.com/search', data=payload,
                       headers={'Content-Type': 'application/json'})
    try:
        with _ur.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except Exception:
        return '', ''
    results = data.get('results', [])
    if not results:
        return '', ''
    # Pick the first result with enough content (not just the top-scored one)
    for best in results:
        source_url = best.get('url', '')
        content = best.get('content', '')
        if content and len(content) > 100:
            return content[:5000], source_url
    return '', ''


def _parse_sogou_results(page_html):
    """Extract article metadata from Sogou WeChat search results HTML."""
    articles = []
    seen_hrefs = set()

    h3_pattern = re.compile(
        r'<h3>\s*<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>\s*</h3>'
        r'(.*?)'
        r'(?=<h3>|</div>\s*<div|</div>\s*</div>|$)',
        re.DOTALL
    )

    for m in h3_pattern.finditer(page_html):
        href = _html_mod.unescape(m.group(1))
        title_html = m.group(2)
        rest_html = m.group(3)

        title = re.sub(r'<[^>]+>', '', title_html).strip()
        title = title.replace('red_beg', '').replace('red_end', '').strip()
        if not title or href in seen_hrefs:
            continue
        seen_hrefs.add(href)

        summary = ''
        sum_m = re.search(r'<p class="txt-info"[^>]*>(.*?)</p>', rest_html, re.DOTALL)
        if sum_m:
            summary = re.sub(r'<[^>]+>', '', sum_m.group(1)).strip()
            summary = summary.replace('red_beg', '').replace('red_end', '').strip()

        account = ''
        acc_m = re.search(r'class="all-time-y2"[^>]*>(.*?)</span>', rest_html, re.DOTALL)
        if acc_m:
            account = re.sub(r'<[^>]+>', '', acc_m.group(1)).strip()

        date = ''
        date_m = re.search(r"timeConvert\('(\d+)'\)", rest_html)
        if date_m:
            ts = int(date_m.group(1))
            try:
                from datetime import datetime
                date = datetime.fromtimestamp(ts).strftime('%Y-%m-%d')
            except Exception:
                pass

        articles.append({
            'title': title,
            'summary': summary,
            'account': account,
            'date': date,
            'redirect_href': href,
            'full_url': ('https://weixin.sogou.com' + _html_mod.unescape(href))
                        if href.startswith('/') else href,
            'imgs': [],
        })

    return articles


def _fetch_weixin_article(redirect_url):
    """Follow a Sogou redirect URL to get the actual WeChat article content."""
    try:
        import scrapling
        try:
            resp = scrapling.DynamicFetcher.fetch(redirect_url, headless=True, timeout=15000)
            html = resp.html_content
            if html and 'antispider' not in html.lower() and 'mp.weixin.qq.com' in html:
                return _extract_weixin_text(html)
            if html and 'antispider' not in html.lower() and len(html) > 2000:
                return _extract_weixin_text(html)
        except Exception:
            pass
        try:
            resp = scrapling.StealthyFetcher.fetch(redirect_url, headless=True, timeout=15000)
            html = resp.html_content
            if html and 'antispider' not in html.lower() and len(html) > 2000:
                return _extract_weixin_text(html)
        except Exception:
            pass
    except Exception:
        pass
    return ''


def _extract_weixin_text(html_str):
    """Extract readable text from a WeChat article HTML page."""
    text = re.sub(r'<script[^>]*>.*?</script>', '', html_str, flags=re.DOTALL)
    text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL)
    content_m = re.search(r'<div class="rich_media_content[^"]*"[^>]*>(.*?)</div>\s*(?:<div|</div>\s*$)',
                          text, re.DOTALL)
    if content_m:
        text = content_m.group(1)
    text = re.sub(r'<br\s*/?>', '\n', text)
    text = re.sub(r'<p[^>]*>', '\n', text)
    text = re.sub(r'</p>', '', text)
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'&nbsp;', ' ', text)
    text = re.sub(r'&amp;', '&', text)
    text = re.sub(r'&lt;', '<', text)
    text = re.sub(r'&gt;', '>', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()
