"""Ігрові новини для сайту: бере свіжі новини IGN (RSS), перекладає заголовок і короткий
опис українською (MyMemory) і пише news.json. Повні статті не копіюються — лише заголовок,
короткий опис, картинка і посилання на оригінал.

Щоб не витрачати безкоштовний ліміт перекладу, вже перекладені новини беруться
з попередньої версії сайту (news.json), а перекладаються тільки нові."""
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

FEED = os.environ.get("NEWS_FEED", "https://feeds.feedburner.com/ign/news")
SOURCE_NAME = os.environ.get("NEWS_SOURCE", "IGN")
PREVIOUS = os.environ.get("NEWS_PREVIOUS", "https://pikoua.github.io/news.json")
LIMIT = 15
MAX_NEW_TRANSLATIONS = 8  # за один запуск, щоб не вичерпати денний ліміт перекладача
DESC_MAX = 220

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
NS = {"media": "http://search.yahoo.com/mrss/"}


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def shorten(text, limit=DESC_MAX):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # обрізаємо по кінцю речення або слова
    m = re.search(r"^(.*[.!?])\s", cut)
    if m and len(m.group(1)) > limit * 0.5:
        return m.group(1)
    return cut.rsplit(" ", 1)[0] + "…"


def image_of(item):
    for tag in ("media:content", "media:thumbnail"):
        el = item.find(tag, NS)
        if el is not None and el.get("url"):
            return el.get("url")
    enc = item.find("enclosure")
    if enc is not None and enc.get("url", "").split("?")[0].lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return enc.get("url")
    m = re.search(r'<img[^>]+src="([^"]+)"', item.findtext("description") or "")
    return html.unescape(m.group(1)) if m else None


def small_image(url):
    """IGN віддає картинки 4K — просимо зменшену версію."""
    if not url:
        return None
    if "ignimgs.com" in url:
        base = url.split("?")[0]
        return base + "?width=640"
    return url


def parse_feed(xml_text):
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        link = (item.findtext("link") or "").strip()
        title = clean(item.findtext("title"))
        if not link or not title:
            continue
        pub = item.findtext("pubDate")
        try:
            published = parsedate_to_datetime(pub).astimezone(timezone.utc).isoformat(timespec="seconds")
        except Exception:
            published = None
        out.append({
            "link": link,
            "title_en": title,
            "desc_en": shorten(clean(item.findtext("description"))),
            "image": small_image(image_of(item)),
            "published": published,
        })
    out.sort(key=lambda n: n["published"] or "", reverse=True)
    return out[:LIMIT]


def translate(text):
    if not text:
        return ""
    url = ("https://api.mymemory.translated.net/get?" +
           urllib.parse.urlencode({"q": text[:480], "langpair": "en|uk"}))
    data = json.loads(get(url))
    if data.get("responseStatus") != 200 or data.get("quotaFinished"):
        raise RuntimeError(f"translate failed: {data.get('responseDetails')}")
    result = html.unescape(data["responseData"]["translatedText"] or "").strip()
    if not result or "MYMEMORY WARNING" in result.upper():
        raise RuntimeError("translate quota warning")
    return result


def load_previous():
    try:
        prev = json.loads(get(PREVIOUS))
        return {n["link"]: n for n in prev.get("items", []) if n.get("title")}
    except Exception as e:
        print(f"warning: previous news: {e}", file=sys.stderr)
        return {}


def main(out_path):
    try:
        items = parse_feed(get(FEED))
    except Exception as e:
        print(f"warning: feed: {e}", file=sys.stderr)
        items = []
    prev = load_previous()
    budget = MAX_NEW_TRANSLATIONS
    result = []
    for n in items:
        old = prev.get(n["link"])
        if old and old.get("translated"):
            n["title"], n["desc"], n["translated"] = old["title"], old.get("desc", ""), True
        elif budget > 0:
            budget -= 1
            try:
                n["title"] = translate(n["title_en"])
                n["desc"] = translate(n["desc_en"])
                n["translated"] = True
            except Exception as e:
                print(f"warning: {e}", file=sys.stderr)
                budget = 0  # перекладач недоступний — решту спробуємо наступного разу
        if not n.get("translated"):
            n["title"], n["desc"], n["translated"] = n["title_en"], n["desc_en"], False
        result.append(n)
    if not result and prev:  # джерело тимчасово недоступне — показуємо попередні новини
        result = sorted(prev.values(), key=lambda n: n.get("published") or "", reverse=True)
    data = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": SOURCE_NAME,
        "items": result,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"news: {len(result)} items, translated {sum(n['translated'] for n in result)}")
    for n in result[:3]:
        print(" -", n["title"])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "news.json")
