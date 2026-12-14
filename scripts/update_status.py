"""Збирає статус для сайту: останнє довге відео YouTube (без Shorts),
чи йде стрім на YouTube і на Twitch. Результат пише у status.json.
Запускається автоматично на GitHub (див. .github/workflows/site.yml)."""
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

YT_HANDLE = os.environ.get("YT_HANDLE", "piko_ua")
YT_CHANNEL_ID = os.environ.get("YT_CHANNEL_ID", "")  # можна вписати вручну, якщо треба
TWITCH_CHANNELS = os.environ.get("TWITCH_CHANNELS", "piko_ua,piko_wot").split(",")
TELEGRAM = os.environ.get("TELEGRAM_CHANNEL", "piko_ua")
TELEGRAM_POSTS = 2

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def get(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "en-US,en;q=0.9",
        "Cookie": "CONSENT=YES+cb; SOCS=CAI",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def safe(fn, *args):
    try:
        return fn(*args)
    except Exception as e:  # мережа/формат змінився — просто пропускаємо
        print(f"warning: {fn.__name__}: {e}", file=sys.stderr)
        return None


def resolve_channel_id(handle):
    html = get(f"https://www.youtube.com/@{handle}")
    for pat in (r'"externalId":"(UC[\w-]{22})"',
                r'<meta itemprop="identifier" content="(UC[\w-]{22})"',
                r'"browseId":"(UC[\w-]{22})"',
                r'youtube\.com/channel/(UC[\w-]{22})'):
        m = re.search(pat, html)
        if m:
            return m.group(1)
    raise ValueError("channel id not found")


NS = {"a": "http://www.w3.org/2005/Atom",
      "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}


def parse_feed(xml_text, skip_shorts=False):
    root = ET.fromstring(xml_text)
    videos = []
    for e in root.findall("a:entry", NS):
        link = e.find("a:link", NS)
        href = link.get("href", "") if link is not None else ""
        if skip_shorts and "/shorts/" in href:
            continue
        videos.append({
            "id": e.findtext("yt:videoId", "", NS),
            "title": e.findtext("a:title", "", NS),
            "published": e.findtext("a:published", "", NS),
        })
    videos = [v for v in videos if v["id"]]
    videos.sort(key=lambda v: v["published"], reverse=True)
    return videos[0] if videos else None


def latest_long_video(cid):
    # UULF… — автоматичний плейлист YouTube лише з довгими відео (без Shorts і стрімів)
    v = safe(lambda: parse_feed(get(
        f"https://www.youtube.com/feeds/videos.xml?playlist_id=UULF{cid[2:]}")))
    if v:
        return v
    # запасний варіант: загальна стрічка каналу, Shorts відкидаємо
    return parse_feed(get(
        f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"), skip_shorts=True)


def parse_youtube_live(html):
    if '"isLiveNow":true' not in html:
        return None
    m = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', html)
    return m.group(1) if m else None


def youtube_live(cid):
    return parse_youtube_live(get(f"https://www.youtube.com/channel/{cid}/live"))


def parse_twitch_live(html):
    return '"isLiveBroadcast":true' in html


def parse_twitch_avatar(html):
    m = re.search(r'<meta (?:property|name)="og:image" content="(https://static-cdn\.jtvnw\.net/[^"]+)"', html)
    return m.group(1) if m else None


def twitch_info(channel):
    html = get(f"https://www.twitch.tv/{channel}")
    return parse_twitch_live(html), parse_twitch_avatar(html)


def parse_telegram_posts(html, channel, limit=TELEGRAM_POSTS):
    """Повертає номери останніх постів каналу (новіші першими) з публічної сторінки t.me/s/…"""
    posts = []
    for m in re.finditer(r'<div class="tgme_widget_message([^"]*)"[^>]*data-post="([^"/]+)/(\d+)"', html):
        classes, ch, num = m.groups()
        if "service_message" in classes or ch.lower() != channel.lower():
            continue
        posts.append(int(num))
    posts = sorted(set(posts), reverse=True)[:limit]
    return [f"{channel}/{n}" for n in posts]


def telegram_posts(channel):
    return parse_telegram_posts(get(f"https://t.me/s/{channel}"), channel)


# ---------- Кількість підписників ----------
TIKTOK = os.environ.get("TIKTOK_USER", "piko.ua")
SITE = os.environ.get("SITE_URL", "https://pikoua.github.io")
TWITCH_GQL_CLIENT = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # публічний id веб-версії Twitch


def parse_count(text):
    """'1,234' / '1.2K' / '12,3 тис.' / '1.5M' -> число"""
    t = text.strip().replace("\u00a0", " ").replace("\u202f", " ")
    m = re.match(r"([\d.,\s]*\d)\s*([KkMmКкМм]|тис|млн)?", t)
    if not m:
        raise ValueError(f"bad count {text!r}")
    num, suf = m.group(1).replace(" ", ""), (m.group(2) or "").lower()
    if suf:
        num = float(num.replace(",", "."))
        return int(round(num * (1000 if suf in ("k", "к", "тис") else 1_000_000)))
    return int(re.sub(r"[.,]", "", num))


def twitch_followers(channel):
    body = json.dumps({"query": f'query{{user(login:"{channel}"){{followers{{totalCount}}}}}}'}).encode()
    req = urllib.request.Request("https://gql.twitch.tv/gql", data=body, headers={
        "Client-Id": TWITCH_GQL_CLIENT, "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return int(json.load(r)["data"]["user"]["followers"]["totalCount"])


def twitch_followers_retry(channel):
    return retry(twitch_followers, channel)


def retry(fn, *args, tries=3):
    for i in range(tries):
        try:
            return fn(*args)
        except Exception:
            if i == tries - 1:
                raise


def _youtube_subs_once(url):
    html = get(url)
    for pat in (r'"subscriberCountText":\{"accessibility":\{"accessibilityData":\{"label":"([^"]+?) subscribers?"',
                r'"subscriberCountText":\{"simpleText":"([^"]+?) subscribers?"',
                r'"content":"([\d.,]+[KM]?) subscribers?"',
                r'([\d.,]+[KM]?) subscribers?'):
        m = re.search(pat, html)
        if m:
            return parse_count(m.group(1))
    i = html.find("subscriber")
    print(f"debug youtube: len={len(html)} snippet={html[max(0, i - 120):i + 40]!r}", file=sys.stderr)
    raise ValueError("youtube subscribers not found")


def youtube_subs(handle):
    urls = [f"https://www.youtube.com/@{handle}?hl=en&gl=US",
            f"https://www.youtube.com/@{handle}/about?hl=en&gl=US",
            f"https://www.youtube.com/@{handle}/videos?hl=en&gl=US"]
    for u in urls:
        try:
            return retry(_youtube_subs_once, u, tries=2)
        except Exception as e:
            err = e
    raise err


def tiktok_followers(user):
    html = retry(get, f"https://www.tiktok.com/@{user}")
    m = re.search(r'"followerCount":(\d+)', html)
    if not m:
        raise ValueError("tiktok followerCount not found")
    return int(m.group(1))


def telegram_subs(channel):
    html = retry(get, f"https://t.me/{channel}")
    m = re.search(r'<div class="tgme_page_extra">\s*([\d][\d\s.,]*)', html)
    if m:
        return parse_count(m.group(1))
    # запасний варіант: превʼю каналу t.me/s/… (там число може бути скорочене: 1.2K)
    html = retry(get, f"https://t.me/s/{channel}")
    m = re.search(r'<span class="counter_value">([^<]+)</span>\s*<span class="counter_type">(?:subscribers|members|підписник)', html)
    if m:
        return parse_count(m.group(1))
    i = html.find("counter")
    print(f"debug telegram: len={len(html)} snippet={html[max(0, i - 80):i + 120]!r}", file=sys.stderr)
    raise ValueError("telegram subscribers not found")


def previous_followers():
    """Попередні цифри з сайту — якщо якась платформа зараз не відповіла."""
    try:
        return json.loads(get(f"{SITE}/status.json?t={int(datetime.now().timestamp())}")).get("followers") or {}
    except Exception as e:
        print(f"warning: previous_followers: {e}", file=sys.stderr)
        return {}


def followers():
    prev = previous_followers()
    res = {}
    for key, fn, arg in ([(f"twitch:{ch}", twitch_followers_retry, ch) for ch in TWITCH_CHANNELS] + [
            ("youtube", youtube_subs, YT_HANDLE),
            ("tiktok", tiktok_followers, TIKTOK),
            ("telegram", telegram_subs, TELEGRAM)]):
        v = safe(fn, arg)
        if v is None:
            v = prev.get(key)
        if v is not None:
            res[key] = v
    return res


def main(out_path):
    cid = YT_CHANNEL_ID or safe(resolve_channel_id, YT_HANDLE)
    latest = safe(latest_long_video, cid) if cid else None
    live_id = safe(youtube_live, cid) if cid else None
    tw_info = {ch: safe(twitch_info, ch) or (None, None) for ch in TWITCH_CHANNELS}
    tw = {ch: info[0] for ch, info in tw_info.items()}
    tw_avatars = {ch: info[1] for ch, info in tw_info.items() if info[1]}
    status = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "youtube": {
            "channelId": cid,
            "latestVideo": latest,
            "isLive": bool(live_id),
            "liveVideoId": live_id,
        },
        "twitch": tw,  # {канал: true/false}, None = не вдалося перевірити
        "twitchAvatars": tw_avatars,  # {канал: посилання на аватарку}
        "followers": followers(),  # {платформа: кількість підписників}
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)
    print(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "status.json")
