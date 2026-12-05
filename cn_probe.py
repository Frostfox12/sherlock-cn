# -*- coding: utf-8 -*-
"""
国内平台用户名探测 v2 —— 三层后端

  L1 HTTP/API   豆瓣 / Gitee / 博客园 / CSDN / B站 / 网易云音乐
  L2 浏览器     知乎 / 微博 / 简书        （Playwright 驱动系统 Edge）
  L3 搜索引擎   其余平台 site: 兜底       （Bing）

用法:
    python cn_probe.py 名字1 [名字2 ...]
    python cn_probe.py 名字 --no-browser --no-search
    python cn_probe.py 名字 --only 豆瓣,微博
    python cn_probe.py 名字 -p socks5://127.0.0.1:7890
"""
import os
import re
import sys
import shutil
import unicodedata
import csv
import json
import time
import argparse
from concurrent.futures import ThreadPoolExecutor

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "config.json")
OUT_ROOT = os.path.join(HERE, "out")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
UA_MOBILE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
BAD_CHARS = '\\/:*?"<>|'


def setup_console():
    """让 Windows 控制台按 UTF-8 输出（否则 GBK 下 ✓ 会抛 UnicodeEncodeError）"""
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    except Exception:
        pass
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

# ---------------- 平台表 ----------------

# L1: URL 直探。200=有，404=无，其余=未知
HTTP_SITES = [
    ("豆瓣", "https://www.douban.com/people/{u}/"),
    ("Gitee", "https://gitee.com/{u}"),
    ("博客园", "https://www.cnblogs.com/{u}/"),
    ("CSDN", "https://blog.csdn.net/{u}"),
]
UNKNOWN_CODES = (403, 412, 418, 429, 468, 503, 521)

# L2: 浏览器。key 对应 detect 分支
BROWSER_SITES = [
    ("知乎", "https://www.zhihu.com/people/{u}"),
    ("微博", "https://s.weibo.com/user?q={u}"),
    ("简书", "https://www.jianshu.com/search?q={u}"),
]

# L3: Bing site: 兜底。域名 -> 平台名
SEARCH_SITES = [
    ("小红书", "xiaohongshu.com"),
    ("抖音", "douyin.com"),
    ("快手", "kuaishou.com"),
    ("雪球", "xueqiu.com"),
    ("酷安", "coolapk.com"),
    ("虎扑", "hupu.com"),
    ("花瓣", "huaban.com"),
    ("语雀", "yuque.com"),
    ("即刻", "okjike.com"),
    ("百度贴吧", "tieba.baidu.com"),
    ("今日头条", "toutiao.com"),
    ("站酷", "zcool.com.cn"),
    ("少数派", "sspai.com"),
    ("思否", "segmentfault.com"),
    ("51CTO", "blog.51cto.com"),
    ("开源中国", "oschina.net"),
    ("腾讯云社区", "cloud.tencent.com"),
    ("阿里云开发者", "developer.aliyun.com"),
    ("V2EX", "v2ex.com"),
    ("InfoQ", "infoq.cn"),
    ("掘金", "juejin.cn"),
]

TAG = {
    "found": "✓存在",
    "none": "✗未注册",
    "unknown": "?未知",
    "error": "!失败",
}
BACKEND_TAG = {"http": "直连", "api": "API", "browser": "浏览器", "search": "搜索"}


# ---------------- 工具 ----------------

def load_cfg():
    cfg = {"timeout": 15, "proxy": ""}
    try:
        with open(CONFIG, "r", encoding="utf-8") as f:
            cfg.update(json.load(f) or {})
    except Exception:
        pass
    return cfg


def proxies_of(proxy):
    return {"http": proxy, "https": proxy} if proxy else None


def safe_name(u):
    s = u.strip()
    for ch in BAD_CHARS:
        s = s.replace(ch, "_")
    return s or "_"


def user_outdir(name):
    d = os.path.join(OUT_ROOT, safe_name(name))
    os.makedirs(d, exist_ok=True)
    return d


def dv(s):
    """显示宽度"""
    import unicodedata
    w = 0
    for ch in s:
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def dpad(s, n):
    s = str(s)
    d = n - dv(s)
    return s + " " * max(0, d)


def dtrunc(s, n):
    s = str(s)
    if dv(s) <= n:
        return s
    out = ""
    w = 0
    for ch in s:
        cw = 2 if __import__("unicodedata").east_asian_width(ch) in ("W", "F") else 1
        if w + cw > n - 1:
            break
        out += ch
        w += cw
    return out + "…"


# ---------------- L1: HTTP 直探 ----------------

def probe_http(name, tpl, sess, cfg):
    url = tpl.format(u=name)
    try:
        r = sess.get(url, timeout=cfg["timeout"], allow_redirects=True)
    except Exception as e:
        return dict(plat=None, status="error", backend="http", url=url, note=type(e).__name__)
    sc = r.status_code
    if sc == 200:
        return dict(plat=None, status="found", backend="http", url=url, note="HTTP 200")
    if sc == 404:
        return dict(plat=None, status="none", backend="http", url=url, note="HTTP 404")
    if sc in UNKNOWN_CODES:
        return dict(plat=None, status="unknown", backend="http", url=url, note="HTTP %d 风控" % sc)
    return dict(plat=None, status="unknown", backend="http", url=url, note="HTTP %d" % sc)


# ---------------- L1: B站搜索 API ----------------

def probe_bili(name, sess, cfg):
    url = "https://space.bilibili.com/"
    try:
        r = sess.get("https://api.bilibili.com/x/web-interface/search/type"
                     "?search_type=bili_user&keyword=" + requests.utils.quote(name),
                     headers={"Referer": "https://www.bilibili.com/"}, timeout=cfg["timeout"])
        j = r.json()
    except Exception as e:
        return dict(plat=None, status="error", backend="api", url="", note=type(e).__name__)
    code = j.get("code")
    data = j.get("data") or {}
    if "v_voucher" in data:
        return dict(plat=None, status="unknown", backend="api", url="", note="触发风控 voucher")
    if code != 0:
        return dict(plat=None, status="unknown", backend="api", url="", note="code=%s" % code)
    users = [(x.get("uname") or "", x.get("mid") or "") for x in (data.get("result") or [])]
    exact = [x for x in users if x[0].lower() == name.lower()]
    if exact:
        return dict(plat=None, status="found", backend="api",
                    url="https://space.bilibili.com/%s" % exact[0][1], note="mid=" + str(exact[0][1]))
    if users:
        return dict(plat=None, status="none", backend="api", url="",
                    note="近似 %d 个：%s" % (len(users), "、".join(u[0] for u in users[:5])))
    return dict(plat=None, status="none", backend="api", url="", note="搜索无匹配用户")


# ---------------- L1: 网易云音乐搜索 API ----------------

def probe_netease(name, sess, cfg):
    try:
        r = sess.post("https://music.163.com/api/search/get",
                      data={"s": name, "type": 1002, "limit": 10, "offset": 0},
                      headers={"Referer": "https://music.163.com/"}, timeout=cfg["timeout"])
        j = r.json()
    except Exception as e:
        return dict(plat=None, status="error", backend="api", url="", note=type(e).__name__)
    profs = ((j.get("result") or {}).get("userprofiles") or [])
    exact = [p for p in profs if (p.get("nickname") or "").lower() == name.lower()]
    if exact:
        uid = exact[0].get("userId")
        return dict(plat=None, status="found", backend="api",
                    url="https://music.163.com/#/user/home?id=%s" % uid, note="uid=" + str(uid))
    if profs:
        return dict(plat=None, status="none", backend="api", url="",
                    note="近似 %d 个：%s" % (len(profs),
                                          "、".join((p.get("nickname") or "?") for p in profs[:5])))
    return dict(plat=None, status="none", backend="api", url="", note="搜索无匹配用户")


# ---------------- L3: Bing 一次搜索覆盖所有平台 ----------------
# 实测：requests 直连 cn.bing.com 会被喂假结果（返回 theme 完全无关的页面），
# 必须用真实浏览器渲染。一次查询 "名字" 拿到前 20 条，再按域名归到各平台。

def _unwrap_bing(u):
    """Bing 有时把结果包成 /ck/a?u=a1<base64>，解出真实地址"""
    if not u or "bing.com/ck" not in u:
        return u
    m = re.search(r"[?&]u=a1([A-Za-z0-9_\-]+)", u)
    if not m:
        return u
    s = m.group(1) + "=" * (-len(m.group(1)) % 4)
    try:
        import base64
        return base64.urlsafe_b64decode(s).decode("utf-8", "replace")
    except Exception:
        return u


def host_match(url, dom):
    from urllib.parse import urlparse
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        return False
    host = host.split(":")[0]
    return host == dom or host.endswith("." + dom)


# ---------------- L2: 浏览器 ----------------

class BrowserProbe:
    def __init__(self, cfg, headless=True):
        self.cfg = cfg
        self.headless = headless
        self.pw = None
        self.browser = None
        self.ctx = None
        self.page = None
        self.err = None

    def start(self):
        try:
            from playwright.sync_api import sync_playwright
        except Exception as e:
            self.err = "playwright 未安装: %s" % type(e).__name__
            return False
        try:
            self.pw = sync_playwright().start()
            kwargs = dict(headless=self.headless,
                          args=["--disable-blink-features=AutomationControlled"])
            try:
                self.browser = self.pw.chromium.launch(channel="msedge", **kwargs)
            except Exception:
                self.browser = self.pw.chromium.launch(**kwargs)
            self.ctx = self.browser.new_context(
                user_agent=UA, locale="zh-CN",
                viewport={"width": 1440, "height": 900})
            self.ctx.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")
            self.page = self.ctx.new_page()
            self.page.set_default_timeout(25000)
            return True
        except Exception as e:
            self.err = "浏览器启动失败: %s" % str(e)[:80]
            return False

    def close(self):
        for obj in (self.ctx, self.browser):
            try:
                obj and obj.close()
            except Exception:
                pass
        try:
            self.pw and self.pw.stop()
        except Exception:
            pass

    def probe(self, plat, url, name):
        pg = self.page
        t0 = time.time()
        try:
            pg.goto(url, timeout=25000, wait_until="domcontentloaded")
        except Exception as e:
            return dict(plat=plat, status="error", backend="browser", url=url,
                        note="打开失败:" + type(e).__name__)
        if plat == "知乎":
            pg.wait_for_timeout(2500)
            try:
                title = pg.title() or ""
                body = " ".join(pg.inner_text("body").split())
            except Exception as e:
                return dict(plat=plat, status="error", backend="browser", url=url, note=type(e).__name__)
            low = name.lower()
            if low in title.lower() and "知乎" in title and "Internal Server Error" not in body:
                return dict(plat=plat, status="found", backend="browser", url=url,
                            note="%.1fs %s" % (time.time() - t0, dtrunc(title, 22)))
            if "Internal Server Error" in body or "你似乎来到了没有知识存在的荒原" in body:
                return dict(plat=plat, status="none", backend="browser", url=url,
                            note="用户页不存在")
            return dict(plat=plat, status="unknown", backend="browser", url=url,
                        note="无法判定:%s" % dtrunc(title, 20))
        if plat == "微博":
            pg.wait_for_timeout(2500)
            try:
                names = [t.strip().split("\n")[0] for t in
                         pg.locator('a[href*="/u/"]').all_inner_texts()]
                hrefs = pg.locator('a[href*="/u/"]').evaluate_all(
                    "els => els.map(e => e.getAttribute('href'))")
            except Exception as e:
                return dict(plat=plat, status="error", backend="browser", url=url, note=type(e).__name__)
            low = name.lower()
            for nm, href in zip(names, hrefs or []):
                if nm and nm.lower() == low:
                    h = str(href or "")
                    if h.startswith("//"):
                        link = "https:" + h
                    elif h.startswith("http"):
                        link = h
                    else:
                        link = "https://weibo.com" + h
                    return dict(plat=plat, status="found", backend="browser", url=link,
                                note="%.1fs 昵称精确匹配" % (time.time() - t0))
            uniq = []
            for n in names:
                if n and n not in uniq:
                    uniq.append(n)
            if uniq:
                return dict(plat=plat, status="none", backend="browser", url=url,
                            note="近似 %d 个：%s" % (len(uniq), "、".join(uniq[:5])))
            return dict(plat=plat, status="none", backend="browser", url=url, note="无搜索结果")
        if plat == "简书":
            pg.wait_for_timeout(2500)
            try:
                body = " ".join(pg.inner_text("body").split())
            except Exception as e:
                return dict(plat=plat, status="error", backend="browser", url=url, note=type(e).__name__)
            if "搜索过于频繁" in body:
                return dict(plat=plat, status="unknown", backend="browser", url=url, note="搜索限流")
            if "未找到相关内容" in body or "0 个结果" in body:
                return dict(plat=plat, status="none", backend="browser", url=url, note="搜索无结果")
            return dict(plat=plat, status="unknown", backend="browser", url=url,
                        note="有结果但无法确认归属")
        return dict(plat=plat, status="unknown", backend="browser", url=url, note="未实现")

    # ---- L3：Bing 通用搜索 + 可选深度搜索 ----
    def _collect(self, url, limit=20, wait=1800):
        """打开一个 Bing 结果页，返回 [(标题, 链接)]"""
        self.page.goto(url, timeout=25000, wait_until="domcontentloaded")
        self.page.wait_for_timeout(wait)
        items = []
        for it in self.page.locator("li.b_algo").all()[:limit]:
            try:
                t = it.locator("h2").first.inner_text(timeout=1200).strip()
            except Exception:
                t = ""
            try:
                href = it.locator("h2 a").first.get_attribute("href", timeout=1200) or ""
            except Exception:
                href = ""
            href = _unwrap_bing(href)
            if href:
                items.append((t, href))
        return items

    def bing_all(self, name, sites=None, deep=False, progress=None):
        sites = sites or SEARCH_SITES
        low = name.lower()
        found = {}
        base = "https://cn.bing.com/search?q=%22" + requests.utils.quote(name) + "%22"
        total = 0
        for first in (1, 11):
            url = base + ("&first=%d" % first if first > 1 else "")
            try:
                items = self._collect(url, wait=1900 if first == 1 else 1500)
                if first == 1 and not items:
                    # Bing 偶尔返回空壳页（连续查询被限），等一会儿再试一次
                    self.page.wait_for_timeout(2500)
                    items = self._collect(url, wait=2400)
            except Exception as e:
                if first == 1:
                    return [dict(plat=p, status="error", backend="search", url=url,
                                 note="Bing " + type(e).__name__) for p, _ in sites]
                break
            if first == 1:
                total = len(items)
            for t, href in items:
                for plat, dom in sites:
                    if plat in found:
                        continue
                    if host_match(href, dom) and (low in t.lower() or low in href.lower()):
                        found[plat] = (href, t)
            if first == 11 and not items:
                break
            if len(found) == len(sites):
                break

        # 深度搜索：对每个没命中的平台，用「名字 + 平台名」再查一次
        if deep:
            missed = [(p, d) for p, d in sites if p not in found]
            for i, (plat, dom) in enumerate(missed, 1):
                if progress:
                    progress(i, len(missed), plat)
                url = ("https://cn.bing.com/search?q="
                       + requests.utils.quote(name + " " + plat))
                try:
                    items = self._collect(url, limit=12, wait=1300)
                except Exception:
                    continue
                for t, href in items:
                    if host_match(href, dom) and (low in t.lower() or low in href.lower()):
                        found[plat] = (href, t)
                        break

        out = []
        for plat, dom in sites:
            if plat in found:
                href, t = found[plat]
                out.append(dict(plat=plat, status="found", backend="search", url=href,
                                note=dtrunc(t, 22)))
            else:
                note = ("Bing 无结果页（可能限流，可加 --deep 重试）" if total == 0
                        else "Bing %d 条无本平台页面" % total)
                out.append(dict(plat=plat, status="unknown", backend="search", url="",
                                note=note))
        return out


# ---------------- 汇总 ----------------

def run_one(name, args, cfg):
    want = {x.strip() for x in args.only.split(",") if x.strip()} if args.only else None

    def sel(pairs):
        if want is None:
            return list(pairs)
        lows = [w.lower() for w in want]
        return [(p, t) for p, t in pairs
                if p in want or any(w in p.lower() for w in lows)]

    http_sites = sel(HTTP_SITES)
    browser_sites = sel(BROWSER_SITES)
    search_sites = [] if args.no_search else sel(SEARCH_SITES)
    _lows = [w.lower() for w in want] if want else []
    api_sites = [p for p in ("B站", "网易云音乐")
                 if want is None or p in want or any(w in p.lower() for w in _lows)]

    sess = requests.Session()
    sess.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    if cfg["proxy"]:
        sess.proxies.update(proxies_of(cfg["proxy"]))
    if "B站" in api_sites:
        try:
            sess.get("https://www.bilibili.com/", timeout=cfg["timeout"])
        except Exception:
            pass

    rows = []
    # ---- L1 并发
    jobs = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for plat, tpl in http_sites:
            jobs.append((plat, ex.submit(probe_http, name, tpl, sess, cfg)))
        if "B站" in api_sites:
            jobs.append(("B站", ex.submit(probe_bili, name, sess, cfg)))
        if "网易云音乐" in api_sites:
            jobs.append(("网易云音乐", ex.submit(probe_netease, name, sess, cfg)))
        for plat, fut in jobs:
            try:
                r = fut.result()
            except Exception as e:
                r = dict(plat=plat, status="error", backend="http", url="", note=type(e).__name__)
            r["plat"] = plat
            rows.append(r)

    # ---- L2 浏览器 + L3 Bing（共用同一个浏览器实例）
    need_browser = (not args.no_browser) and (browser_sites or search_sites)
    if need_browser:
        bp = BrowserProbe(cfg, headless=not args.headful)
        if bp.start():
            for plat, tpl in browser_sites:
                print("  [浏览器] %s ..." % plat, file=sys.stderr, flush=True)
                rows.append(bp.probe(plat, tpl.format(u=requests.utils.quote(name)), name))
            if search_sites:
                print("  [搜索] Bing 索引 %d 个平台%s ..."
                      % (len(search_sites), "（含深度搜索）" if args.deep else ""),
                      file=sys.stderr, flush=True)
                prog = (lambda i, n, p: print("  [深搜] %d/%d %s ..." % (i, n, p),
                                              file=sys.stderr, flush=True)) if args.deep else None
                rows.extend(bp.bing_all(name, search_sites, deep=args.deep, progress=prog))
            bp.close()
        else:
            for plat, _ in browser_sites:
                rows.append(dict(plat=plat, status="unknown", backend="browser", url="",
                                 note=bp.err or "浏览器不可用"))
            for plat, _ in search_sites:
                rows.append(dict(plat=plat, status="unknown", backend="search", url="",
                                 note="需要浏览器"))
    elif args.no_browser:
        for plat, _ in browser_sites:
            rows.append(dict(plat=plat, status="unknown", backend="browser", url="",
                             note="--no-browser 已跳过"))
        for plat, _ in search_sites:
            rows.append(dict(plat=plat, status="unknown", backend="search", url="",
                             note="--no-browser 已跳过"))
    return rows


def wrap_cell(text, width):
    """按显示宽度折行（中文算 2），返回行列表，至少一行"""
    if width <= 1:
        return [""]
    lines, cur, cw = [], "", 0
    for ch in str(text):
        w = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if cw + w > width:
            lines.append(cur)
            cur, cw = ch, w
        else:
            cur += ch
            cw += w
    lines.append(cur)
    return lines or [""]


def render(name, rows, elapsed, term_width=0):
    if term_width:
        term = term_width
    else:
        try:
            term = shutil.get_terminal_size((120, 30)).columns
        except Exception:
            term = 120
    W0 = max(10, max([dv(r["plat"]) for r in rows] + [4]) + 2)
    W1, W2 = 8, 6
    W3 = max(24, term - W0 - W1 - W2 - 5)
    W = [W0, W1, W2, W3]
    top = "┌" + "┬".join("─" * w for w in W) + "┐"
    mid = "├" + "┼".join("─" * w for w in W) + "┤"
    bot = "└" + "┴".join("─" * w for w in W) + "┘"
    print(top)
    print("│" + "│".join(dpad(h, w) for h, w in zip(["平台", "结果", "来源", "说明 / 链接"], W)) + "│")
    print(mid)
    order = {"found": 0, "unknown": 1, "error": 2, "none": 3}
    rows = sorted(rows, key=lambda r: (order.get(r["status"], 9), r["plat"]))
    for r in rows:
        note = r.get("note") or ""
        url = r.get("url") or ""
        if r["status"] == "found" and url:
            detail = (note + "  " if note else "") + url
        else:
            detail = note
        cells = [
            wrap_cell(r["plat"], W[0]),
            wrap_cell(TAG.get(r["status"], r["status"]), W[1]),
            wrap_cell(BACKEND_TAG.get(r["backend"], r["backend"]), W[2]),
            wrap_cell(detail, W[3]),
        ]
        for i in range(max(len(c) for c in cells)):
            parts = []
            for w, c in zip(W, cells):
                parts.append(dpad(c[i] if i < len(c) else "", w))
            print("│" + "│".join(parts) + "│")
    print(bot)
    found = [r for r in rows if r["status"] == "found"]
    print("  %s  查询 %s —— 命中 %d / 共 %d 个平台，用时 %.1fs"
          % (name, "", len(found), len(rows), elapsed))


def export(name, rows):
    d = user_outdir(name)
    p = os.path.join(d, "%s_cn.csv" % safe_name(name))
    if os.path.isfile(p):
        hdir = os.path.join(d, "_history")
        os.makedirs(hdir, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(os.path.getmtime(p)))
        tgt = os.path.join(hdir, stamp + "_" + os.path.basename(p))
        n = 1
        while os.path.exists(tgt):
            tgt = os.path.join(hdir, "%s_%d_%s" % (stamp, n, os.path.basename(p)))
            n += 1
        os.replace(p, tgt)
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["username", "platform", "backend", "status", "url", "note"])
        for r in rows:
            w.writerow([name, r["plat"], r["backend"], r["status"], r.get("url", ""), r.get("note", "")])
    return p


def main():
    setup_console()
    ap = argparse.ArgumentParser(description="国内平台用户名探测")
    ap.add_argument("names", nargs="*", help="要查的用户名，可多个")
    ap.add_argument("-p", "--proxy", default="", help="代理，如 socks5://127.0.0.1:7890")
    ap.add_argument("--no-browser", action="store_true", help="跳过浏览器层（知乎/微博/简书）")
    ap.add_argument("--no-search", action="store_true", help="跳过 Bing site: 兜底层")
    ap.add_argument("--headful", action="store_true", help="浏览器显示窗口（默认无头）")
    ap.add_argument("--only", default="", help="只查这些平台，逗号分隔")
    ap.add_argument("--width", type=int, default=0, help="强制表格宽度（默认跟随终端）")
    ap.add_argument("--deep", action="store_true",
                    help="深度搜索：对未命中的平台逐个用「名字+平台名」再查一遍（慢，约 +30s）")
    args = ap.parse_args()

    names = [n.strip() for n in args.names if n.strip()]
    if not names:
        names = [input("用户名 > ").strip()]
        names = [n for n in names if n]

    cfg = load_cfg()
    if args.proxy:
        cfg["proxy"] = args.proxy

    print("国内平台探测 | 平台数 %d（直连 %d / API 2 / 浏览器 %d / 搜索 %d）"
          % (len(HTTP_SITES) + 2 + (0 if args.no_browser else len(BROWSER_SITES))
             + (0 if args.no_search else len(SEARCH_SITES)),
             len(HTTP_SITES), 0 if args.no_browser else len(BROWSER_SITES),
             0 if args.no_search else len(SEARCH_SITES)))
    print()

    for name in names:
        t0 = time.time()
        print("=== %s ===" % name)
        rows = run_one(name, args, cfg)
        el = time.time() - t0
        render(name, rows, el, args.width)
        p = export(name, rows)
        print("  结果已存：%s" % p)
        print()


if __name__ == "__main__":
    main()
