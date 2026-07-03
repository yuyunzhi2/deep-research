# Deep-Research 配图与微信公众号源增强 Design

> Status: Approved (2026-07-03)
> Author: hoolulu / Codex

## 目标

在现有 4-Task 报告流水线上做两处增强，不重构主链路：

1. **配图**：为报告每个子节（`### N.x`）配一张图，图文契合，图片下载到本地。
2. **微信公众号源**：接入搜狗微信搜索 + Scrapling 抓取公众号文章全文。

## 背景

- 报告产出链路：Task2（搜索+抓取→`data-pool.json`）→ Task3（按章写 `chapter-N.md`）→ Task4（`dr_tools.py assemble-report` 装配）→ `generate_pages.py` 离线浏览页。
- 报告纯 Markdown，目前无图片处理。
- `sources.json` 无微信公众号源；task2 A 类引擎只有通用搜狗 `www.sogou.com/web`，没有 `weixin.sogou.com`。

## 决策（用户已确认）

1. 配图来源：B（从已抓取文章 HTML 抽 `img`，图文同源）为主 + A（SearXNG `?category=images` 图搜）补强。
2. 图文契合判定：大模型识图，逐图判断与子节正文的相关性。
3. 图片落地：下载到本地 `reports/{LANG}/assets/`。
4. 配图粒度：每个子节（`### N.x`）一张。
5. 微信源：加到 `sources.json` 走 Layer 3，允许 task2 对它用 stealthy/dynamic 抓取。

## 架构

### 新增 Task 3.5 — Image Curation（主 agent 执行）

位置：Task3 写章之后、Task4 装配之前。由**主 agent** 执行（多模态校验需主 agent 能力）。

流程：
1. `dr_tools.py curate-images` 扫描 `chapter-*.md` 的 `[IMG:...]` 占位标记 → 下载候选图到 `{SKILLDIR}/reports/{LANG}/assets/` → 输出 `{TMPDIR}/images-to-verify.json`。
2. 主 agent 逐条读图 + 子节正文片段，判断相关性。不契合 → 换下一个候选；全部失败 → 该子节无图。
3. `dr_tools.py apply-images` 按校验结果把 `[IMG:...]` 替换为 `![alt](assets/img-N-seq.ext)` 或删除。
4. Task4 正常装配（图片已是相对路径，无需改动）。

### A. 微信公众号源（Task2 Layer 3）

- `sources.json` 新增 `weixin_sogou`：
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
- schema 新增可选字段 `fetch`（`stealthy` / `dynamic` / `get`，默认 `get`）。
- task2 prompt Layer 3：`fetch=stealthy` 的源用 `scrapling_bulk_stealthy_fetch` 抓搜索结果页；从返回内容提取 `mp.weixin.qq.com/s/...` 链接追加进 Step 4 抓取队列。
- 容错：搜狗频控/验证码 → 跳过，不阻塞。

### B. 候选图片采集（Task2）

- Step 4 抓取时，把每篇成功页面的原始 HTML 持久化到 `{TMPDIR}/scraped/<hash>.html`。
- `dr_tools.py extract-images`：解析 `<img src>`，过滤图标/头像/追踪像素（尺寸阈值、域名黑名单、alt 关键词），按 `parent_url` 分组，写回 `data-pool.json` 新字段 `images[]`。
- 兜底 A：某子问题候选图 < 2 时，SearXNG `?category=images` 补搜，结果图连同 source page URL 进 `images[]`，标 `origin=searxng`。

### C. 章节配图占位（Task3）

- task3 prompt 增加规则：每个子节在合适位置写占位标记：
  ```
  [IMG:子节id|首选图url|alt|候选2url|候选3url]
  ```
  候选来自该子节所引用来源在 data-pool 中的 images。无候选则写 `[IMG:NONE]`。
- 占位只记录选择意图，不下载、不渲染。

### D. 图片校验与落地（Task 3.5）

`curate-images` / `apply-images` 两个子命令（见上「Task 3.5」）。

## 容错与降级

- 微信源：频控/验证码 → 跳过。
- 图片：任一步失败 → 该子节无图，报告照常产出。
- 无多模态能力 → 跳过识图校验，直接采用 Task3 首选图（降级）。

## 涉及文件

- `sources.json`（+1 源、+`fetch` 字段）
- `prompts/task2_data_collection.md`（Layer 3 微信说明 + 图片采集 + SearXNG 图搜兜底）
- `prompts/task3_chapter_agent.md`（`[IMG:...]` 占位规则）
- `SKILL.md`（新增 Task 3.5 流程描述 + 配图质量标准条目）
- `tools/dr_tools.py`（`extract-images` / `curate-images` / `apply-images` 三个子命令）
- `profiles.json`（可选：`images_per_subsection`，默认 1）

## 测试

- `dr_tools.py` 新子命令单测：HTML 样本→图列表、标记解析/下载 mock、替换/删除。
- 端到端：quick 模式中文主题，验证 `assets/` 生成、图片渲染、微信源被调用或 graceful skip。
