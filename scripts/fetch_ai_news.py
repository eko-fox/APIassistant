#!/usr/bin/env python3
"""Fetch, filter, and edit daily AI news for The Daily Prophet · AI Edition."""

import datetime
import email.utils
import html
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

FEEDS = [
    ("OpenAI", "https://openai.com/news/rss.xml", 8),
    ("Google AI", "https://blog.google/technology/ai/rss/", 8),
    (
        "Anthropic",
        "https://news.google.com/rss/search?q=Anthropic+OR+Claude+when:7d&hl=en-US&gl=US&ceid=US:en",
        8,
    ),
    ("量子位", "https://www.qbitai.com/feed", 8),
    (
        "AI 简讯",
        "https://news.google.com/rss/search?q=OpenAI+OR+Claude+OR+Gemini+OR+DeepSeek+OR+%E5%A4%A7%E6%A8%A1%E5%9E%8B+when:3d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        12,
    ),
    ("Hugging Face", "https://huggingface.co/blog/feed.xml", 6),
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/", 6),
]

BOILERPLATE_PATTERNS = [
    r"we[’']re on a journey to advance and democratize artificial intelligence",
    r"^a blog post by .+ on hugging face\.?$",
    r"^see the news\.?$",
]

PROTECTED_TERMS = [
    "Hugging Face",
    "OpenAI",
    "Anthropic",
    "DeepSeek",
    "Gemini",
    "Claude",
    "ChatGPT",
    "Codex",
    "Sora",
    "Llama",
    "Qwen",
    "Mistral",
    "Perplexity",
    "Cursor",
    "GitHub",
    "NVIDIA",
    "Google AI",
    "Google",
    "Meta AI",
    "Apple",
    "Microsoft",
    "xAI",
    "Grok",
    "API",
    "MCP",
    "Agent",
    "LLM",
    "GPT",
]

MODEL_KEYWORDS = [
    "gpt", "claude", "gemini", "deepseek", "qwen", "llama", "grok", "mistral",
    "openai", "anthropic", "hugging face", "model", "api", "pricing", "token",
    "benchmark", "open-source", "open source", "weights", "reasoning", "release",
    "模型", "接口", "开源", "发布", "降价", "额度", "上下文", "推理", "多模态", "权重",
]

UA = "Mozilla/5.0 (compatible; APIassistant-AI-News/2.0)"


def clean(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def is_boilerplate(text: str) -> bool:
    low = (text or "").strip().lower()
    if not low:
        return True
    for pat in BOILERPLATE_PATTERNS:
        if re.search(pat, low, re.I):
            return True
    return False


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def page_summary(url: str) -> str:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=10) as resp:
            text = resp.read(250000).decode("utf-8", "ignore")
        patterns = [
            r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']description["\']',
            r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)',
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                cand = clean(match.group(1))[:280]
                if not is_boilerplate(cand):
                    return cand
    except Exception:
        pass
    return ""


def translate_fallback(text: str) -> str:
    text = clean(text)
    if not text or has_cjk(text):
        return text
    placeholders = {}
    masked = text
    for idx, term in enumerate(PROTECTED_TERMS):
        token = f"__TERM{idx}__"
        pattern = re.compile(rf"\b{re.escape(term)}\b", re.I)
        if pattern.search(masked):
            masked = pattern.sub(token, masked)
            placeholders[token] = term
    try:
        query = urllib.parse.quote(masked[:500])
        url = (
            "https://translate.googleapis.com/translate_a/single"
            "?client=gtx&sl=auto&tl=zh-CN&dt=t&q=" + query
        )
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=12) as resp:
            parts = json.loads(resp.read().decode("utf-8"))
        out = "".join(p[0] for p in parts[0] if p and p[0]).strip()
    except Exception:
        out = masked
    for token, term in placeholders.items():
        out = re.sub(re.escape(token), term, out, flags=re.I)
    return re.sub(r"\s+", " ", out).strip()


def parse_date(raw: str) -> float:
    if not raw:
        return 0.0
    try:
        return email.utils.parsedate_to_datetime(raw).timestamp()
    except Exception:
        pass
    try:
        return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def fetch_candidates():
    items = []
    for source, url, limit in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=18) as resp:
                raw = resp.read()
            root = ET.fromstring(raw)
            nodes = root.findall(".//item")
            is_atom = False
            if not nodes:
                nodes = root.findall(".//{http://www.w3.org/2005/Atom}entry")
                is_atom = True

            for node in nodes[:limit]:
                if is_atom:
                    ns = "{http://www.w3.org/2005/Atom}"
                    title = clean(node.findtext(ns + "title") or "")
                    link_el = node.find(ns + "link")
                    link = clean(link_el.attrib.get("href", "") if link_el is not None else "")
                    summary = clean(
                        node.findtext(ns + "summary")
                        or node.findtext(ns + "content")
                        or ""
                    )[:260]
                    raw_date = clean(
                        node.findtext(ns + "updated")
                        or node.findtext(ns + "published")
                        or ""
                    )
                else:
                    title = clean(node.findtext("title") or "")
                    link = clean(node.findtext("link") or "")
                    summary = clean(node.findtext("description") or "")[:260]
                    raw_date = clean(node.findtext("pubDate") or "")

                # Google News RSS puts title repeated in description; strip boilerplate
                if source in ("Anthropic", "AI 简讯") and title and summary.startswith(title[:20]):
                    summary = ""
                if is_boilerplate(summary):
                    summary = page_summary(link) if source not in ("Anthropic", "AI 简讯") else ""

                # Clean trailing " - MediaName" on Google News titles
                if source in ("Anthropic", "AI 简讯"):
                    title = re.sub(r"\s*[-–—]\s*[^-–—]{2,24}$", "", title).strip()

                if title and link:
                    items.append(
                        {
                            "title": title,
                            "link": link,
                            "source": source,
                            "summary": summary,
                            "published": raw_date,
                            "_stamp": parse_date(raw_date),
                        }
                    )
        except Exception as exc:
            print(f"feed skipped: {source} -> {exc}")

    # Deduplicate by link and normalized title
    seen_links = set()
    seen_titles = set()
    deduped = []
    for item in sorted(items, key=lambda x: x["_stamp"], reverse=True):
        norm_title = re.sub(r"[\W_]+", "", item["title"].lower())[:32]
        if item["link"] in seen_links or (norm_title and norm_title in seen_titles):
            continue
        seen_links.add(item["link"])
        if norm_title:
            seen_titles.add(norm_title)
        deduped.append(item)

    return deduped[:40]


def classify_fallback(item):
    blob = f"{item['title']} {item['summary']} {item['source']}".lower()
    is_model = any(k in blob for k in MODEL_KEYWORDS)
    cat = "model" if is_model else "industry"
    if any(k in blob for k in ["release", "launch", "introducing", "发布", "上线", "推出", "开源"]):
        tag = "模型上新" if is_model else "重磅发布"
    elif any(k in blob for k in ["api", "price", "pricing", "降价", "接口", "额度"]):
        tag = "接口风向"
    elif item["source"] in ("OpenAI", "Anthropic", "Google AI"):
        tag = "大厂动态"
    elif item["source"] == "Hugging Face":
        tag = "开源动态"
    else:
        tag = "行业要闻"
    return cat, tag


def edit_with_ai(candidates):
    api_key = os.environ.get("AI_NEWS_API_KEY", "").strip()
    if not api_key:
        return None

    api_base = (os.environ.get("AI_NEWS_API_BASE") or "https://api.heibaiwoof.com/v1").strip().rstrip("/")
    model = (os.environ.get("AI_NEWS_MODEL") or "gemini-2.5-flash").strip()

    compact = []
    for idx, c in enumerate(candidates[:25]):
        compact.append(
            {
                "idx": idx,
                "source": c["source"],
                "title": c["title"],
                "summary": c["summary"][:140],
                "published": c["published"],
            }
        )

    system_prompt = (
        "你是《预言家日报 · AI 版》的主编，服务对象是运营 AI API 中转站的站长团队。"
        "请从候选新闻中精选 12 到 15 条最有价值、去重后的新闻，兼顾两类："
        "1) category='model'：新模型发布、OpenAI/Anthropic/Google/DeepSeek 等大厂动态、API 与定价变动、开源重磅；"
        "2) category='industry'：AI 行业大事件、爆款产品、政策风向、重要研究。"
        "过滤掉冷门广告、无关硬件跑分或重复报道。"
        "请严格返回合法 JSON 对象，不要包含 markdown 代码块或多余文字，结构如下：\n"
        '{"headline_banner":"20到34字的今日头版号外导语，带一点报纸腔但清晰说人话",'
        '"items":[{"idx":0,"title_zh":"自然流畅的中文标题，保留OpenAI/Claude/Gemini/DeepSeek/Hugging Face/GPT等英文专有名词",'
        '"summary_zh":"1到2句有信息量的中文总结（头条可写2到3句），绝不机翻、不写空话",'
        '"category":"model或industry","tag":"2到4字复古印章标签，如模型上新/大厂动态/接口风向/开源重磅/行业要闻/深度观察",'
        '"is_headline":false}]}\n'
        "其中必须且仅有一条最重要、最炸裂的新闻 is_headline 为 true，并排在数组第一位。"
    )

    payload = {
        "model": model,
        "temperature": 0.3,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(compact, ensure_ascii=False)},
        ],
    }

    try:
        req = urllib.request.Request(
            f"{api_base}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": UA,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"].strip()
        content = re.sub(r"<think>[\s\S]*?</think>", "", content, flags=re.I).strip()
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
        m = re.search(r"\{[\s\S]*\}", content)
        if m:
            content = m.group(0)
        parsed = json.loads(content)

        edited = []
        used_idx = set()
        for row in parsed.get("items", []):
            idx = row.get("idx")
            if not isinstance(idx, int) or idx < 0 or idx >= len(candidates) or idx in used_idx:
                continue
            used_idx.add(idx)
            orig = candidates[idx]
            cat = row.get("category") if row.get("category") in ("model", "industry") else "industry"
            edited.append(
                {
                    "title": orig["title"],
                    "title_zh": clean(row.get("title_zh") or orig["title"]),
                    "link": orig["link"],
                    "source": orig["source"],
                    "category": cat,
                    "tag": clean(row.get("tag") or ("模型动态" if cat == "model" else "行业要闻"))[:6],
                    "is_headline": bool(row.get("is_headline")),
                    "summary": orig["summary"],
                    "summary_zh": clean(row.get("summary_zh") or orig["summary"]),
                    "published": orig["published"],
                }
            )

        if len(edited) < 5:
            print("AI editor returned too few items, falling back")
            return None

        # Ensure exactly one headline at index 0
        headlines = [i for i, x in enumerate(edited) if x["is_headline"]]
        if not headlines:
            edited[0]["is_headline"] = True
        else:
            hi = headlines[0]
            for i, x in enumerate(edited):
                x["is_headline"] = (i == hi)
            if hi != 0:
                edited.insert(0, edited.pop(hi))

        banner = clean(parsed.get("headline_banner") or "")
        return {"editor_mode": "ai", "headline_banner": banner, "items": edited}
    except Exception as exc:
        print(f"AI editor skipped (fallback will run): {exc}")
        return None


def build_fallback(candidates):
    selected = candidates[:18]
    out = []
    for idx, c in enumerate(selected):
        cat, tag = classify_fallback(c)
        title_zh = translate_fallback(c["title"])
        summary_zh = translate_fallback(c["summary"]) if c["summary"] else ""
        out.append(
            {
                "title": c["title"],
                "title_zh": title_zh,
                "link": c["link"],
                "source": c["source"],
                "category": cat,
                "tag": tag,
                "is_headline": idx == 0,
                "summary": c["summary"],
                "summary_zh": summary_zh,
                "published": c["published"],
            }
        )
    banner = out[0]["title_zh"][:36] if out else "今日魔法界 AI 资讯已送达"
    return {"editor_mode": "fallback", "headline_banner": banner, "items": out}


def main():
    candidates = fetch_candidates()
    print(f"fetched candidates: {len(candidates)}")
    if not candidates:
        raise SystemExit("No news items fetched from any source")

    result = edit_with_ai(candidates)
    if result is None:
        result = build_fallback(candidates)

    now = datetime.datetime.now(datetime.timezone.utc).astimezone(
        datetime.timezone(datetime.timedelta(hours=8))
    )
    epoch = datetime.date(2026, 10, 1)
    issue_no = max(1, (now.date() - epoch).days + 1)

    data = {
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "issue_no": issue_no,
        "editor_mode": result["editor_mode"],
        "headline_banner": result["headline_banner"],
        "items": result["items"],
    }

    with open("ai_news.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"wrote ai_news.json: mode={data['editor_mode']}, items={len(data['items'])}")


if __name__ == "__main__":
    main()
