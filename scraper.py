# Created by 青云 on 2026/10/21.
"""新车上市 & 降价 数据抓取。只用标准库。

- 降价榜：懂车帝排行榜接口 rank_data_type=52（本地经销商报价，按城市）
- 月销量榜：懂车帝排行榜接口 rank_data_type=11（支持 month=YYYYMM）
- 新车上市 / 即将上市：Google News RSS 标题解析
- 近期上市 / 即将上市（补充）：汽车之家新车频道（按月分组，编辑整理），连不上时用新浪汽车新车日历
懂车帝接口没有公开文档，类型编号为实测结果。
"""
import gzip, html, json, re, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta, date
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).parent
DATA_FILE = ROOT / "data.json"
CST = timezone(timedelta(hours=8))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/128.0 Safari/537.36")
CITIES = ["杭州", "上海", "北京", "广州", "深圳", "成都", "武汉", "南京"]
RANK_API = "https://www.dongchedi.com/motor/pc/car/rank_data"
SALES_MONTHS = 6


def fetch(url, timeout=20, raw=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read()
    if b[:2] == b"\x1f\x8b":
        b = gzip.decompress(b)
    return b if raw else b.decode("utf-8", "ignore")


def rank(rank_type, city="杭州", count=50, offset=0, month=""):
    q = urllib.parse.urlencode({"aid": 1839, "app_name": "auto_web_pc", "city_name": city, "count": count,
                                "offset": offset, "rank_data_type": rank_type, "month": month, "nation": 0})
    d = json.loads(fetch(f"{RANK_API}?{q}"))
    return (d.get("data") or {}).get("list") or [], (d.get("data") or {}).get("paging") or {}


def slim(x):
    return {"id": x["series_id"], "name": x["series_name"], "brand": x.get("brand_name", ""),
            "img": x.get("image", "").replace("tplv-resize:640:0", "tplv-resize:240:0"),
            "price": x.get("price", ""), "min": x.get("min_price"), "max": x.get("max_price")}


# ── 降价榜（按城市）──────────────────────────────────────
def cuts():
    out = {}
    for city in CITIES:
        items, total = [], 0
        for off in (0, 50):
            lst, paging = rank(52, city=city, offset=off)
            total = paging.get("total", total)
            # cfg：降幅最大的那一款配置（懂车帝 car_list 第一项）；排行接口没有级别 / 能源类型字段
            items += [{**slim(x), "cut": x.get("descender_price"), "pct": x.get("count"),
                       "cfg": ((x.get("car_list") or [{}])[0] or {}).get("car_name", "")} for x in lst if x.get("descender_price")]
            time.sleep(0.2)
        if items:
            out[city] = {"total": total, "items": items}
    if not out:
        raise ValueError("no cut data")
    return out


# ── 月销量榜（近 6 个月）──────────────────────────────────
def sales(old):
    known = old.get("sales", {})
    out = {}
    m = datetime.now(CST).date().replace(day=1)
    checked = 0
    while len(out) < SALES_MONTHS and checked < SALES_MONTHS + 3:
        m = (m - timedelta(days=1)).replace(day=1)
        key = m.strftime("%Y%m")
        checked += 1
        # 已结束且已抓过的月份不再请求（最近一个月每天刷新，数据可能补录）
        if key in known and len(out) > 0:
            out[key] = known[key]
            continue
        items = []
        for off in (0, 50):
            lst, _ = rank(11, month=key, offset=off)
            items += [{**slim(x), "sales": x.get("count"), "rank": x.get("rank")} for x in lst]
            time.sleep(0.2)
        if items:
            out[key] = items
    if not out:
        raise ValueError("no sales")
    return dict(sorted(out.items(), reverse=True))


# ── 新车上市（新闻标题解析）────────────────────────────────
PRICE_RE = re.compile(r"(\d{1,3}(?:\.\d{1,2})?)(?:\s*万元?)?(?:\s*[-–—~～至]\s*(\d{1,3}(?:\.\d{1,2})?))?\s*万")
DATE_RE = re.compile(r"(?:将于|定档|官宣|于)?\s*(\d{1,2})月(\d{1,2})日(?:晚)?\s*(?:正式)?(?:全球|焕新|全新)?(?:上市|发布|开启交付)")
# 剥掉价格、日期、营销用语后，取「上市 / 预售」前面的最后一段作为车型名
STRIP_RE = re.compile(r"【[^】]*】|[“”\"'《》！!]|(?:限时|超级)?(?:置换价|置换|权益价|起售价|预售价|售价|售|指导价|官方指导价|一口价|补贴后)?\s*\d+(?:\.\d+)?\s*万元?"
                      r"(?:\s*[-–—~～至]\s*\d+(?:\.\d+)?\s*万元?)?起?|将于\s*\d+月\d+日(?:晚)?|于?\s*\d+月\d+日|正式|官宣|定档|即将|全球|焕新")
GENERIC = ("全新", "新款", "第二代", "第三代", "二代", "三代", "大", "新")
BRANDS = ("比亚迪", "吉利", "长安", "奇瑞", "大众", "丰田", "本田", "日产", "别克", "宝马", "奔驰", "奥迪", "小鹏", "蔚来", "理想",
          "小米", "零跑", "问界", "极氪", "领克", "哈弗", "坦克", "深蓝", "阿维塔", "智己", "岚图", "腾势", "方程豹", "捷达", "红旗")
NOISE = ("销量", "降价", "召回", "财报", "股价", "营收", "国补", "补贴", "以旧换新", "车展", "预计", "或将", "曝光", "谍照", "申报",
         "FAQ", "值不值", "什么时候", "明年", "多少钱", "怎么样", "？", "?")   # 问答式 SEO 文和推测性内容不算新车上市


def price_of(title):
    """只认售价：带「售价 / 预售价 / 指导价…」前缀、「X 万起」或价格区间；「优惠 / 降 / 省 X 万」不算。"""
    for m in PRICE_RE.finditer(title):
        before, after = title[max(0, m.start() - 4):m.start()], title[m.end():m.end() + 1]
        if re.search(r"优惠|降|省|让利|减|补贴|送|返", before):
            continue
        if m.group(2) or after == "起" or title[m.end() - 1:m.end() + 2].startswith("万元起") or \
                re.search(r"售价?|预售价?|指导价|起售价|权益价|置换价?|限时|一口价|补贴后", before):
            return [float(m.group(1)), float(m.group(2) or m.group(1))]
    return None


def launches():
    out = []
    queries = [("正式上市 售价 万元 when:21d", "launched"), ("将于 月 日 上市 预售 when:30d", "upcoming"),
               ("新车 上市 指导价 万 when:21d", "launched")]
    err = None
    for i, (q, kind) in enumerate(queries):
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": q, "hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"})
        time.sleep(3 if i else 0)
        try:                                         # 偶尔 429 限流：某一组失败不影响其它组
            root = ET.fromstring(fetch(url))
        except Exception as e:
            err = e
            continue
        for it in root.iter("item"):
            title, src = it.findtext("title") or "", it.find("source")
            source = (src.text or "") if src is not None else ""
            if source and title.endswith(" - " + source):
                title = title[: -len(source) - 3]
            title = html.unescape(title).strip()
            if "上市" not in title and "预售" not in title or any(w in title for w in NOISE):
                continue
            try:
                pub = parsedate_to_datetime(it.findtext("pubDate")).astimezone(CST)
            except Exception:
                continue
            seg = next((s for s in re.split(r"[，,|｜：:；;!！?？]", title) if re.search(r"上市|预售|发布", s)), title)
            head = re.split(r"上市|开启预售|开启预订|预售|发布", STRIP_RE.sub(" ", seg))[0]
            parts = [x for x in re.split(r"[\s/、]+", head) if x]
            name = parts[-1] if parts else ""
            if len(parts) >= 2 and re.fullmatch(r"[A-Za-z0-9\-\.]+", name):   # 「小鹏 MONA L05」这类英文型号带上前一段
                name = parts[-2] + " " + name
            # 泛指多款车的盘点、数码产品等不是具体车型
            if len(name) < 2 or re.search(r"新车|多款|几款|\d款新|^\d款|这两款|最近|一大波|公布|重磅|^级|vivo|香港|手机", name):
                name = ""
            pr = price_of(title)
            dm = DATE_RE.search(title)
            launch_date = None
            if dm:
                y = pub.year + (1 if int(dm.group(1)) < pub.month - 6 else 0)
                try:
                    launch_date = date(y, int(dm.group(1)), int(dm.group(2))).isoformat()
                except ValueError:
                    pass
            upcoming = bool(launch_date and launch_date > pub.date().isoformat()) or ("预售" in title and "上市" not in seg.replace("预售", ""))
            out.append({"title": title, "url": it.findtext("link"), "source": source, "time": pub.isoformat(),
                        "name": name[:24], "price": pr,
                        "presale": "预售" in title, "date": launch_date or (None if upcoming else pub.date().isoformat()),
                        "status": "upcoming" if upcoming else "launched"})
    # 同一车型多家报道：去掉年款 / 代际 / 品牌等修饰后，按包含关系去重，保留最新一条
    def norm(nm):
        k = re.sub(r"\d{4}款|款|纯电续航\d+公里|续航\d+公里|闪充豪华旗舰轿车|宣布|官宣", "", nm)
        for w in BRANDS + GENERIC:
            k = k.replace(w, "")
        return re.sub(r"\W", "", k).lower()
    res = []
    for n in sorted(out, key=lambda x: x["time"], reverse=True):
        k = norm(n["name"])
        if not k:                                    # 没识别出车型名的标题丢弃，避免把行业新闻当新车
            continue
        dup = next((r for r in res if k in r["_k"] or r["_k"] in k), None)
        if dup:
            # 同车型的其它报道存成列表（详情里展示），最多 12 条
            if len(dup.setdefault("also", [])) < 12:
                dup["also"].append({k: n[k] for k in ("title", "url", "source", "time")})
            if not dup["price"] and n["price"]:
                dup["price"] = n["price"]
            continue
        n["_k"] = k
        res.append(n)
    for r in res:
        r.pop("_k", None)
    if not res:
        raise err or ValueError("no launches")
    return res[:60]


# ── 汽车之家新车频道：按月分组的上市报道 + 即将上市日期 ─────────
AUTOHOME = "https://www.autohome.com.cn/newbrand/"
NOT_LAUNCHED = re.compile(r"将于|将在|即将|将上市|曝光|前瞻|汇总|预订|预售|探馆|规划|车型信息|预告|官图|申报|公布售价时间")


SINA = "https://auto.sina.com.cn/newcar/"


def newcars():
    """汽车之家（条目多）→ 海外线路偶尔握手超时，重试一次 → 仍不行用新浪「新车日历」（只有近期几款，但有具体日期）"""
    errs = []
    for fn in (newcars_autohome, newcars_autohome, newcars_sina):
        try:
            return fn()
        except Exception as e:
            errs.append(f"{fn.__name__[8:]}: {e}")
            print("newcars", errs[-1])
    raise ValueError("; ".join(errs[1:]))


def newcars_sina():
    t = fetch(SINA)
    now = datetime.now(CST).date()
    old_day = (now - timedelta(days=45)).isoformat()
    launched, coming = [], []
    for li in re.findall(r'<li>\s*<p class="tit"><span class="date">.*?</li>', t, re.S):
        day = re.search(r'class="date">(20\d\d-\d\d-\d\d)<', li)
        nm = re.search(r'class="name"><a href="([^"]+)"[^>]*>([^<]+)<', li)
        if not day or not nm or day.group(1) < old_day:
            continue
        d, u, name = day.group(1), re.sub(r"^(?:https?:)?//", "https://", nm.group(1)), html.unescape(nm.group(2)).strip()
        if d > now.isoformat():
            coming.append({"date": d, "name": name, "url": u})
        else:
            launched.append({"month": d[:7], "title": f"{name}（{int(d[5:7])}月{int(d[8:])}日上市）", "url": u})
    if not launched and not coming:
        raise ValueError("新车日历为空，版式可能变了")
    return {"src": {"name": "新浪汽车 新车日历", "url": SINA}, "launched": launched[::-1], "coming": sorted(coming, key=lambda x: x["date"])}


def newcars_autohome():
    b = fetch(AUTOHOME, raw=True)
    try:
        t = b.decode("utf-8")
    except UnicodeDecodeError:
        t = b.decode("gb18030", "ignore")
    text = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()
    link = lambda u: re.sub(r"^(?:http:)?//", "https://", u.split("#")[0])
    now = datetime.now(CST).date()
    recent = {now.strftime("%Y-%m"), (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")}   # 只要本月和上月，旧车进不来
    launched = []
    parts = re.split(r'<dt class="month">\s*(20\d\d)年(\d{1,2})月\s*</dt>', t)
    for y, m, seg in zip(parts[1::3], parts[2::3], parts[3::3]):
        month = f"{y}-{int(m):02d}"
        if month not in recent:
            continue
        for dd in re.findall(r'<dd class="carinfo">(.*?)</dd>', seg, re.S):
            a, ti = re.search(r'href="([^"]+/news/[^"]+)"', dd), re.search(r'class="title">(.*?)</span>', dd, re.S)
            title = text(ti.group(1)) if ti else ""
            if a and "上市" in title and not NOT_LAUNCHED.search(title):
                launched.append({"month": month, "title": title, "url": link(a.group(1))})
    coming = []
    for y, m, d, name, u in re.findall(r'<span>(20\d\d)年(\d{1,2})月(\d{1,2})日</span>\s*<span>([^<]+)</span>.*?href="([^"]+)"', t, re.S):
        day = f"{y}-{int(m):02d}-{int(d):02d}"
        if day >= now.isoformat():
            coming.append({"date": day, "name": html.unescape(name).strip(), "url": link(u)})
    if not launched:
        raise ValueError("本月和上月都没有上市报道，版式可能变了")
    return {"src": {"name": "汽车之家新车频道", "url": AUTOHOME}, "launched": launched[:40], "coming": sorted(coming, key=lambda x: x["date"])[:12]}


def main():
    old = {}
    if DATA_FILE.exists():
        try:
            old = json.loads(DATA_FILE.read_text("utf-8"))
        except Exception:
            old = {}
    now = datetime.now(CST).isoformat(timespec="seconds")
    sources = []

    def run(name, fn, key, *args):
        try:
            res = fn(*args)
            sources.append({"name": name, "ok": True, "count": len(res["launched"]) if key == "newcars" else len(res), "updated": now})
            return res
        except Exception as e:
            prev = next((s for s in old.get("sources", []) if s["name"] == name), {})
            sources.append({"name": name, "ok": False, "error": str(e)[:120], "updated": prev.get("updated")})
            return old.get(key) or ({} if key in ("cuts", "sales", "newcars") else [])

    data = {
        "updated": now,                          # 每次都变 = 心跳，保证每次运行都有提交
        "cities": CITIES,
        "cuts": run("懂车帝 降价榜", cuts, "cuts"),
        "sales": run("懂车帝 月销量", sales, "sales", old),
        "launches": run("新车上市新闻", launches, "launches"),
        "newcars": run("新车频道", newcars, "newcars"),
        "sources": sources,
    }
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    c = data["cuts"].get("杭州", {})
    print("cuts", {k: (v["total"], len(v["items"])) for k, v in data["cuts"].items()})
    print("hz top", [(x["name"], x["price"], x["cut"], x["pct"]) for x in c.get("items", [])[:3]])
    print("sales", {k: (len(v), v[0]["name"], v[0]["sales"]) for k, v in data["sales"].items()})
    print("launches", len(data["launches"]))
    for x in data["launches"][:12]:
        print("  ", x["status"], x["date"], x["name"], x["price"], len(x.get("also", [])), "|", x["title"][:46])
    nc = data["newcars"] or {}
    print("newcars", len(nc.get("launched", [])), [(x["month"], x["title"]) for x in nc.get("launched", [])[:4]], nc.get("coming", [])[:3])
    print("failed", [s["name"] for s in sources if not s["ok"]])


if __name__ == "__main__":
    main()
