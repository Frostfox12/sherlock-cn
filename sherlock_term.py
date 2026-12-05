# -*- coding: utf-8 -*-
"""
Sherlock 终端 · 跨平台用户名溯源

用法：双击 run.bat，或 python sherlock_term.py
依赖：pip install sherlock-project
"""
import csv
import json
import os
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_ROOT = os.path.join(BASE, "out")
CFG_PATH = os.path.join(BASE, "config.json")

# ---------------------------------------------------------------- 常用站点
# 已核对 sherlock 0.16.2 data.json，下列名称全部有效
FAST_SITES = [
    "GitHub", "Reddit", "Instagram", "TikTok", "Twitter", "YouTube",
    "Pinterest", "Twitch", "Telegram", "VK", "Medium", "SoundCloud",
    "Spotify", "Behance", "Dribbble", "Flickr", "Patreon", "DeviantArt",
    "GitLab", "Keybase", "HackerNews", "Kaggle", "LeetCode", "Strava",
]

DEFAULT_CFG = {
    "timeout": 15,
    "proxy": "",
    "nsfw": False,
    "print_all": True,
    "xlsx": False,          # 额外导出 Excel（比 csv 慢）
}

# ---------------------------------------------------------------- 颜色
R = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
BLUE = "\033[34m"
MAGENTA = "\033[35m"
GREY = "\033[90m"


def enable_vt():
    """Windows 控制台开启 ANSI 转义"""
    if os.name != "nt":
        return
    try:
        import ctypes

        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        k.GetConsoleMode(h, ctypes.byref(mode))
        k.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        pass


def setup_console():
    """强制控制台 UTF-8 + ANSI，避免中文乱码"""
    if os.name == "nt":
        try:
            import ctypes

            k = ctypes.windll.kernel32
            k.SetConsoleOutputCP(65001)
            k.SetConsoleCP(65001)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    enable_vt()


# ---------------------------------------------------------------- 显示宽度
def dwidth(s):
    w = 0
    for ch in s:
        if unicodedata.east_asian_width(ch) in ("F", "W"):
            w += 2
        elif unicodedata.combining(ch):
            continue
        else:
            w += 1
    return w


def dtrunc(s, n):
    if dwidth(s) <= n:
        return s
    out, w = "", 0
    for ch in s:
        cw = 2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1
        if w + cw > n - 1:
            break
        out += ch
        w += cw
    return out + "…"


def dpad(s, n, right=False):
    s = dtrunc(s, n)
    gap = " " * max(0, n - dwidth(s))
    return gap + s if right else s + gap


def hr(ch="─", n=88):
    return ch * n


def box_top(title="", n=88):
    if not title:
        return CYAN + "┌" + hr(n=n - 2) + "┐" + R
    inner = " " + title + " "
    return CYAN + "┌" + inner + hr(n=n - 2 - dwidth(inner)) + "┐" + R


def box_mid(n=88):
    return CYAN + "├" + hr(n=n - 2) + "┤" + R


def box_bot(n=88):
    return CYAN + "└" + hr(n=n - 2) + "┘" + R


def box_row(text, n=88):
    return CYAN + "│" + R + " " + text + " " * max(0, n - 4 - dwidth(text)) + CYAN + "│" + R


# ---------------------------------------------------------------- 配置
def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.isfile(CFG_PATH):
        try:
            with open(CFG_PATH, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


def save_cfg(cfg):
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 环境
def find_sherlock():
    p = shutil.which("sherlock")
    if p:
        return p
    cand = os.path.join(os.path.dirname(sys.executable), "Scripts", "sherlock.exe")
    return cand if os.path.isfile(cand) else None


DATA_CN = os.path.join(BASE, "data_cn.json")   # 官方站点表 + 国内站点


def site_data_path():
    """优先用合并表（含豆瓣/Gitee/博客园），否则回退官方表"""
    if os.path.isfile(DATA_CN):
        return DATA_CN
    try:
        import sherlock_project

        return os.path.join(os.path.dirname(sherlock_project.__file__),
                            "resources", "data.json")
    except Exception:
        return None


def site_names():
    """读取站点表，拿全部合法站点名"""
    p = site_data_path()
    if not p:
        return []
    try:
        with open(p, encoding="utf-8") as f:
            return list(json.load(f).keys())
    except Exception:
        return []


def cn_site_names():
    """国内扩展站点（仅当合并表存在时有效）"""
    p = site_data_path()
    if not p or p != DATA_CN:
        return []
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return [k for k in ("Douban", "Gitee", "Cnblogs") if k in d]
    except Exception:
        return []


# ---------------------------------------------------------------- 扫描
STATUS_MAP = {
    "Claimed": ("✓", "存在", GREEN),
    "Available": ("✗", "未注册", GREY),
    "Unknown": ("!", "连接失败", YELLOW),
    "Illegal": ("⚠", "非法名", MAGENTA),
}


BAD_CHARS = '\\/:*?"<>|'


def user_outdir(username):
    """结果目录按用户名命名：out/<用户名>/"""
    safe = "".join("_" if c in BAD_CHARS else c for c in username).strip(" .") or "unknown"
    return os.path.join(OUT_ROOT, safe)


def _archive_old(dst):
    """覆盖前把旧结果存到 _history/<时间戳>_<原名>"""
    if not os.path.isfile(dst):
        return
    hdir = os.path.join(os.path.dirname(dst), "_history")
    os.makedirs(hdir, exist_ok=True)
    stamp = datetime.fromtimestamp(os.path.getmtime(dst)).strftime("%Y%m%d_%H%M%S")
    target = os.path.join(hdir, stamp + "_" + os.path.basename(dst))
    n = 1
    while os.path.exists(target):
        target = os.path.join(hdir, "%s_%d_%s" % (stamp, n, os.path.basename(dst)))
        n += 1
    shutil.move(dst, target)


def distribute(tmpdir, usernames):
    """把临时目录里的结果按用户名归档到 out/<用户名>/，返回目录列表"""
    dirs = []
    for u in usernames:
        d = user_outdir(u)
        os.makedirs(d, exist_ok=True)
        for ext in (".csv", ".txt", ".xlsx", ".json"):
            src = os.path.join(tmpdir, u + ext)
            if os.path.isfile(src):
                dst = os.path.join(d, os.path.basename(u) + ext)
                _archive_old(dst)
                shutil.move(src, dst)
        dirs.append(d)
    shutil.rmtree(tmpdir, ignore_errors=True)
    return dirs


def run_scan(exe, usernames, sites, cfg, total_sites):
    """执行 sherlock，实时打印找到的站点，返回 (输出目录列表, 耗时, 命中数, 是否中断)"""
    # 先扫到临时目录，结束后按用户名分发
    outdir = os.path.join(OUT_ROOT, "_tmp")
    shutil.rmtree(outdir, ignore_errors=True)
    os.makedirs(outdir, exist_ok=True)

    cmd = [exe]
    cmd += usernames
    cmd += ["--timeout", str(cfg["timeout"]), "--no-color", "-fo", outdir]
    if cfg["print_all"]:
        cmd.append("--print-all")
    else:
        cmd.append("--print-found")
    # 结果目录按用户名归档，csv/txt 始终导出，保证 out/<用户名>/ 一定有内容
    cmd += ["--csv", "--txt"]
    if cfg.get("xlsx"):
        cmd.append("--xlsx")
    if cfg["nsfw"]:
        cmd.append("--nsfw")
    if cfg["proxy"].strip():
        cmd += ["--proxy", cfg["proxy"].strip()]
    data_path = site_data_path()
    if data_path:
        cmd += ["--json", data_path]
    # 全站模式不逐个 --site（484 个参数过长且无意义）
    if sites and len(sites) < 200:
        for s in sites:
            cmd += ["--site", s]

    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    # 过滤 sherlock 的广告尾巴
    noise = ("Go deeper", "Try OSINTSearch", "osintsearch.org", "Search completed with")

    print()
    print("  " + DIM + "  ".join([os.path.basename(exe), *usernames][:4]) + R)
    print("  " + GREY + "扫描 %d 个站点 · 超时 %ss%s%s" % (
        total_sites, cfg["timeout"],
        " · 代理 " + cfg["proxy"] if cfg["proxy"].strip() else "",
        " · NSFW" if cfg["nsfw"] else "") + R)
    print()

    t0 = time.time()
    found = 0
    seen = 0
    deadline_hit = False

    p = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1, env=env,
    )

    try:
        for line in p.stdout:
            line = line.rstrip("\r\n")
            if not line.strip():
                continue
            if any(n in line for n in noise):
                continue
            if line.startswith("[*] Checking username"):
                continue

            if line.startswith("[+] "):
                seen += 1
                found += 1
                body = line[4:]
                name, _, url = body.partition(": ")
                print("  " + GREEN + "✓" + R + " " + dpad(name, 22) + " " + DIM + url + R)
            elif line.startswith("[-] "):
                seen += 1
            else:
                print("  " + GREY + "· " + dtrunc(line, 80) + R, end="\r")
            if seen % 25 == 0 and seen:
                pass
    except KeyboardInterrupt:
        p.terminate()
        deadline_hit = True
        print("\n  " + YELLOW + "已中断" + R)
    finally:
        try:
            p.wait(timeout=10)
        except Exception:
            p.kill()

    elapsed = time.time() - t0
    dirs = distribute(outdir, usernames)
    return dirs, elapsed, found, deadline_hit


def read_rows(usernames):
    rows = []
    for u in usernames:
        path = os.path.join(user_outdir(u), u + ".csv")
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                rows.append(r)
    return rows


def render(rows, usernames, elapsed, dirs):
    buckets = {}
    for r in rows:
        buckets.setdefault(r.get("exists", "?"), []).append(r)

    total = len(rows)
    n_claim = len(buckets.get("Claimed", []))
    n_avail = len(buckets.get("Available", []))
    n_unk = len(buckets.get("Unknown", []))
    n_ill = len(buckets.get("Illegal", []))

    print()
    print("  " + GREEN + BOLD + "✓ 找到 %d" % n_claim + R +
          "   " + GREY + "未注册 %d" % n_avail + R +
          "   " + YELLOW + "连接失败 %d" % n_unk + R +
          ("   " + MAGENTA + "非法 %d" % n_ill + R if n_ill else "") +
          "   " + DIM + "共 %d 站 · %.1fs" % (total, elapsed) + R)
    print()

    show = [r for r in rows if r.get("exists") in ("Claimed", "Illegal")]
    if not show:
        print("  " + DIM + "没有命中任何站点（可能是站点被墙、或该用户名确实不存在）" + R)
        print()
        for d in dirs or []:
            print("  " + GREY + "结果目录：" + d + R)
            for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                print("  " + GREY + "  " + f + R)
        return

    show.sort(key=lambda r: (0 if r.get("exists") == "Claimed" else 1, r.get("name", "").lower()))

    w_name, w_stat, w_url = 20, 10, 52
    print(box_top("命中 %d 个站点" % len(show)))
    print(CYAN + "│" + R + " " + BOLD + dpad("站点", w_name) + " " +
          dpad("状态", w_stat) + " " + dpad("链接", w_url) + R + " " + CYAN + "│" + R)
    print(box_mid())
    for r in show:
        icon, label, color = STATUS_MAP.get(r.get("exists"), ("?", "未知", DIM))
        url = r.get("url_user") or r.get("url_main") or ""
        row = (dpad(r.get("name", ""), w_name) + " " +
               color + dpad(label, w_stat - 1) + R + " " +
               DIM + dpad(url, w_url) + R)
        print(CYAN + "│" + R + " " + row + " " + CYAN + "│" + R)
    print(box_bot())
    print()
    for d in dirs or []:
        print("  " + GREY + "结果目录：" + d + R)
        files = sorted(os.listdir(d)) if os.path.isdir(d) else []
        for f in files:
            print("  " + GREY + "  " + f + R)


def render_all(rows):
    show = [r for r in rows if r.get("exists") in STATUS_MAP]
    show.sort(key=lambda r: (list(STATUS_MAP).index(r.get("exists")), r.get("name", "").lower()))
    w_name, w_stat, w_url = 20, 10, 52
    print()
    print(box_top("全部 %d 站" % len(show)))
    for r in show:
        icon, label, color = STATUS_MAP.get(r.get("exists"), ("?", "未知", DIM))
        url = r.get("url_user") or ""
        row = (dpad(r.get("name", ""), w_name) + " " +
               color + dpad(label, w_stat - 1) + R + " " +
               DIM + dpad(url, w_url) + R)
        print(CYAN + "│" + R + " " + row + " " + CYAN + "│" + R)
    print(box_bot())
    print()


# ---------------------------------------------------------------- 交互
def banner(cfg):
    all_sites = site_names()
    n = len(all_sites) if all_sites else 482
    print()
    print(CYAN + BOLD + "  ╔" + "═" * 86 + "╗" + R)
    print(CYAN + BOLD + "  ║" + R + BOLD +
          dpad("  S H E R L O C K   用户名溯源终端", 86) + CYAN + "║" + R)
    print(CYAN + BOLD + "  ║" + R + GREY +
          dpad("  %d 个站点 · 超时 %ss · %s" % (
              n, cfg["timeout"],
              ("代理 " + cfg["proxy"]) if cfg["proxy"].strip() else "直连"), 86) + CYAN + "║" + R)
    print(CYAN + BOLD + "  ╚" + "═" * 86 + "╝" + R)
    print()


def menu(cfg):
    print("  " + BOLD + "选择模式" + R)
    print("  " + GREEN + "[1]" + R + " 快速扫描   " + GREY + "常用 %d 站，约 20 秒" % len(FAST_SITES) + R)
    print("  " + GREEN + "[2]" + R + " 全站扫描   " + GREY + "%d 站，3~10 分钟" % (len(site_names()) or 482) + R)
    print("  " + GREEN + "[3]" + R + " 自定义     " + GREY + "手工指定站点" + R)
    print("  " + GREEN + "[4]" + R + " 设置       " + GREY + "代理 / 超时 / NSFW / 导出" + R)
    print("  " + GREEN + "[5]" + R + " 历史结果   " + GREY + "查看 out/ 下的记录" + R)
    print("  " + GREEN + "[6]" + R + " 国内平台   " + GREY + "豆瓣 / Gitee / CSDN / 博客园 / B站" + R)
    print("  " + GREY + "[0]" + R + " 退出")
    print()


def ask_usernames():
    print("  " + BOLD + "输入用户名" + R + GREY + "（多个用空格或逗号分隔，支持 zhang{?}san 变体）" + R)
    s = input("  " + CYAN + "> " + R).strip()
    if not s:
        return []
    for sep in (",", "，", "、", ";"):
        s = s.replace(sep, " ")
    return [x for x in s.split() if x]


def ask_sites(all_sites):
    print("  " + GREY + "输入站点名，逗号分隔（如 GitHub,Reddit,Twitter）；留空=全部" + R)
    print("  " + GREY + "输入 ?关键词 可搜索站点，如 ?tik" + R)
    s = input("  " + CYAN + "> " + R).strip()
    if not s:
        return None
    s = s.replace("，", ",").replace("、", ",")
    if s.startswith("?"):
        kw = s[1:].strip().lower()
        hits = [n for n in all_sites if kw in n.lower()][:30]
        print("  " + GREY + "匹配 %d 个：%s" % (len(hits), ", ".join(hits)) + R)
        return None
    picked, bad = [], []
    for part in s.split(","):
        part = part.strip()
        if not part:
            continue
        match = [n for n in all_sites if n.lower() == part.lower()]
        if match:
            picked.append(match[0])
        else:
            bad.append(part)
    if bad:
        print("  " + YELLOW + "以下站点不在列表中，已跳过：" + ", ".join(bad) + R)
    return picked or None


def settings(cfg):
    while True:
        print()
        print(box_top("设置"))
        print(CYAN + "│" + R + " " + dpad("1  超时(秒)", 16) + STR(cfg["timeout"]))
        print(CYAN + "│" + R + " " + dpad("2  代理", 16) + STR(cfg["proxy"] or "（无，直连）"))
        print(CYAN + "│" + R + " " + dpad("3  含 NSFW 站点", 16) + STR("是" if cfg["nsfw"] else "否"))
        print(CYAN + "│" + R + " " + dpad("4  额外导出 xlsx", 16) + STR("是" if cfg.get("xlsx") else "否"))
        print(CYAN + "│" + R + " " + dpad("5  记录全部站点", 16) + STR("是" if cfg["print_all"] else "否"))
        print(box_bot())
        c = input("  " + CYAN + "改哪项（回车返回）> " + R).strip()
        if not c:
            save_cfg(cfg)
            return
        if c == "1":
            v = input("  超时秒数 [%s] > " % cfg["timeout"]).strip()
            if v.isdigit() and int(v) > 0:
                cfg["timeout"] = int(v)
        elif c == "2":
            v = input("  代理地址（如 socks5://127.0.0.1:7890，留空=直连）> ").strip()
            cfg["proxy"] = v
        elif c in ("3", "4", "5"):
            key = {"3": "nsfw", "4": "xlsx", "5": "print_all"}[c]
            cfg[key] = not cfg[key]
        save_cfg(cfg)
        print("  " + GREEN + "已保存" + R)


def STR(v):
    return CYAN + str(v) + R + " " + CYAN + "│" + R


def history():
    if not os.path.isdir(OUT_ROOT):
        print("  " + GREY + "还没有历史记录" + R)
        return
    dirs = [d for d in os.listdir(OUT_ROOT)
            if os.path.isdir(os.path.join(OUT_ROOT, d)) and d != "_tmp"]
    if not dirs:
        print("  " + GREY + "还没有历史记录" + R)
        return
    dirs.sort(key=lambda d: os.path.getmtime(os.path.join(OUT_ROOT, d)), reverse=True)
    dirs = dirs[:15]
    print()
    for i, d in enumerate(dirs, 1):
        p = os.path.join(OUT_ROOT, d)
        files = [f for f in os.listdir(p) if f.endswith((".csv", ".txt"))]
        mt = datetime.fromtimestamp(os.path.getmtime(p)).strftime("%m-%d %H:%M")
        print("  " + CYAN + "[%d]" % i + R + " " + dpad(d, 22) + GREY + mt +
              "   %d 个文件" % len(files) + R)
    c = input("\n  " + CYAN + "看哪个（回车返回）> " + R).strip()
    if c.isdigit() and 1 <= int(c) <= len(dirs):
        p = os.path.join(OUT_ROOT, dirs[int(c) - 1])
        rows = []
        for f in os.listdir(p):
            if f.endswith(".csv"):
                with open(os.path.join(p, f), encoding="utf-8-sig", newline="") as fh:
                    rows += list(csv.DictReader(fh))
        if rows:
            render_all(rows)
        else:
            print("  " + GREY + "目录：" + p + R)


def main():
    setup_console()
    os.makedirs(OUT_ROOT, exist_ok=True)
    cfg = load_cfg()

    exe = find_sherlock()
    if not exe:
        print(RED + "  未找到 sherlock 命令，请先运行：pip install sherlock-project" + R)
        input("  回车退出...")
        return

    all_sites = site_names()

    while True:
        try:
            banner(cfg)
            menu(cfg)
            choice = input("  " + CYAN + "选择 > " + R).strip()

            if choice == "0":
                print("  " + GREY + "bye" + R)
                return
            if choice == "4":
                settings(cfg)
                continue
            if choice == "5":
                history()
                input("  " + GREY + "回车返回..." + R)
                continue
            if choice == "6":
                users = ask_usernames()
                if users:
                    cp = os.path.join(BASE, "cn_probe.py")
                    if os.path.isfile(cp):
                        print()
                        subprocess.call([sys.executable, cp] + users)
                    else:
                        print("  " + RED + "缺少 cn_probe.py（国内平台探测脚本）" + R)
                    input("  " + GREY + "回车返回..." + R)
                continue

            mode = {"1": "fast", "2": "all", "3": "custom"}.get(choice)
            if not mode:
                continue

            users = ask_usernames()
            if not users:
                continue

            if mode == "fast":
                picked = FAST_SITES
            elif mode == "all":
                picked = all_sites or None
            else:
                picked = ask_sites(all_sites)
                if not picked:
                    print("  " + GREY + "未指定站点，跳过" + R)
                    continue

            total = len(picked) if picked else (len(all_sites) or 482)
            dirs, elapsed, _found, interrupted = run_scan(exe, users, picked or [], cfg, total)
            rows = read_rows(users)

            if rows:
                render(rows, users, elapsed, dirs)
                while True:
                    print()
                    print("  " + GREY + "[a] 显示全部站点  [o] 打开命中链接  [回车] 返回主菜单" + R)
                    k = input("  " + CYAN + "> " + R).strip().lower()
                    if k == "a":
                        render_all(rows)
                    elif k == "o":
                        import webbrowser
                        n = 0
                        for r in rows:
                            if r.get("exists") == "Claimed" and r.get("url_user"):
                                webbrowser.open(r["url_user"])
                                n += 1
                                if n >= 20:
                                    break
                        print("  " + GREEN + "已打开 %d 个" % n + R)
                    else:
                        break
            else:
                print("  " + YELLOW + "没有产生结果文件（扫描可能被中断或全部超时）" + R)
                input("  " + GREY + "回车返回..." + R)

        except KeyboardInterrupt:
            print("\n  " + GREY + "已退出" + R)
            return
        except Exception as e:
            print("  " + RED + "出错：%s" % e + R)
            input("  " + GREY + "回车继续..." + R)


if __name__ == "__main__":
    main()
