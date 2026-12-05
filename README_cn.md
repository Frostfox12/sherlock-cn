# 国内平台扩展说明（sherlock 补丁）

## 一、有没有现成的补丁 / 插件？

**没有。** 查证记录：

| 来源 | 结果 |
|---|---|
| PyPI `sherlock-project` 0.16.2 自带 `data.json` | 482 站，中国大陆平台只有 **Gitee** 一个 |
| GitHub 搜 `sherlock chinese` / `sherlock 中文` | 1538 / 526 条，无相关扩展项目 |
| maigret（soxoj/maigret，号称 10000+ 站） | `sites.md` 里中国站点只有 Bilibili、Ruby China 两条 |
| GitHub 搜 `whatsmyname chinese` | 196 条，无关 |

所以国内站点得自己补。本目录已经补好，覆盖 **30 个平台**。

## 二、三层探测架构

国内平台的坑各不相同：有的直接给 404，有的是 SPA（状态码永远 200），有的要登录，有的有人机验证。
所以 `cn_probe.py` 按「能用最笨的办法就用最笨的办法」从上往下退：

| 层 | 手段 | 平台数 | 单次耗时 | 适用 |
|---|---|---|---|---|
| **L1 直连** | requests + 桌面 UA，看 200/404 | 4 | 1~2s | 静态页 + 简单 API |
| **L2 浏览器** | Playwright 驱动系统 Edge | 3 | 3~4s each | 页面要 JS 渲染、可读 DOM 判定 |
| **L3 搜索** | Playwright 开 Bing，搜 `"名字"`，按域名归属 | 21 | 一次 3s 覆盖全部 | 有登录墙/人机验证/纯 SPA |

关键实测（这些坑踩过，别重走）：

- **requests 直连 `cn.bing.com` 会被喂假结果**——查 `site:xiaohongshu.com+ahbei` 返回的是 B 站/DeepSeek/向日葵等完全无关页面。**必须用真实浏览器**渲染 Bing，结果才真。
- **Bing 查询要加引号**（`"ahbei"`），不加会飘到大词上。
- **Bing 结果链接有时包成 `bing.com/ck/a?u=a1<base64url>`**，脚本里 `_unwrap_bing()` 负责解出真实地址。
- **B 站必须带 `Referer: https://www.bilibili.com/` 且先 GET 首页拿 `buvid3` cookie**，否则 API 返回风控。带 wbi 签名的接口现在返 `v_voucher` 风控，只能走老的 `/x/web-interface/search/type`。
- **知乎不存在的用户页返回的是 "Internal Server Error" 文本**（HTTP 仍是 200），所以判定看 body，不看状态码。
- **Playwright 不用下载 chromium**：`channel="msedge"` 直接调系统 Edge（`C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe`）。

## 三、30 个平台清单

**L1 直连（4）**

| 平台 | 判定 |
|---|---|
| 豆瓣 | `/people/<u>/` 200=存在 / 404=无 |
| Gitee | `/<u>` 200 / 404 |
| 博客园 | `www.cnblogs.com/<u>/` 200 / 404 |
| CSDN | `blog.csdn.net/<u>` 200 / 521 风控页（无此用户） |

**L1 API（2）**

| 平台 | 判定 |
|---|---|
| B 站 | 搜索 API `bili_user` 取 `data.result[].uname` 精确匹配 → `space.bilibili.com/<mid>` |
| 网易云音乐 | `POST music.163.com/api/search/get` `type=1002`，`result.userprofiles[].nickname` 精确匹配 → `music.163.com/#/user/home?id=<uid>` |

**L2 浏览器（3）**

| 平台 | 判定 |
|---|---|
| 知乎 | `/people/<u>`：body 无 "Internal Server Error" 且 title 含名字 = 存在 |
| 微博 | `s.weibo.com/user?q=<u>` 拿 `a[href*="/u/"]` 昵称列表精确匹配 |
| 简书 | `/search?q=<u>` body 含「未找到相关内容」= 无；含「搜索过于频繁」= 未知 |

**L3 Bing 搜索（21）**：小红书、抖音、快手、站酷、花瓣、雪球、少数派、掘金、百度贴吧、今日头条、即刻、语雀、酷安、思否、51CTO、InfoQ、V2EX、开源中国、腾讯云社区、阿里云开发者社区、虎扑。

判定逻辑：Bing 前 20 条里，某条结果的 **域名属于该平台** 且（标题 或 链接）**含查询名**（不区分大小写）→ 存在，取该链接。
注意：抖音只有这条路径能拿到 `sec_uid`（`douyin.com/user/MS4wLjABAAAA...`）。

## 四、状态语义（重要）

| 显示 | 含义 |
|---|---|
| ✓存在 | 确定有，附链接 |
| ✗未注册 | 直连/浏览器层确认该用户名不存在 |
| ?未知 | **搜索层没搜到**（Bing 未收录），或平台风控/限流/人机验证 |

搜索层的「?未知」不等于「没注册」——这个人可能在小红书有号但没被 Bing 索引。要确认只能手动开无痕窗口试。

## 五、文件结构

```
D:\py_project\sherlock\
├─ data_cn.json     # 官方 482 站 + 豆瓣 + 博客园 = 484 站（sherlock --json 用）
├─ cn_probe.py      # 三层探测器，30 个国内平台
├─ sherlock_term.py # 菜单 [6] 调 cn_probe；全站扫描改用 data_cn.json
├─ run.bat
└─ out\
   └─ <用户名>\
      ├─ <用户名>.csv        # sherlock 结果
      ├─ <用户名>.txt
      ├─ <用户名>_cn.csv     # 国内平台结果（username,platform,backend,status,url,note）
      └─ _history\          # 同名重复扫描时旧文件挪这里
```

## 六、用法

```bat
:: 全量（30 平台，约 28s）
python cn_probe.py ahbei

:: 多个名字
python cn_probe.py 张三 李四

:: 只查几个平台（逗号分隔，大小写/简称都模糊匹配：csdn → CSDN，网易 → 网易云音乐）
python cn_probe.py ahbei --only 豆瓣,微博,知乎
python cn_probe.py ahbei --only B站,CSDN

:: --only 会真正裁剪——只点纯直连/API 平台时完全不启动浏览器（2.7s）

:: 跳过浏览器（只剩 6 个直连/API 平台，约 2s）
python cn_probe.py ahbei --no-browser

:: 跳过搜索层（保留直连+API+浏览器 9 个，约 12s）
python cn_probe.py ahbei --no-search

:: 看着浏览器跑（调试用）
python cn_probe.py ahbei --headful

:: 走代理
python cn_probe.py -p socks5://127.0.0.1:7890 ahbei

:: 表格宽度：默认跟随终端，链接超长自动折行（不会截断）
python cn_probe.py ahbei --width 62

:: 深度搜索：对没命中的平台逐个用「名字+平台名」再查一遍（慢 30s，能多挖出抖音/贴吧这类）
python cn_probe.py frostfox --deep
```

双击 `cn_probe.bat` 也能直接跑（等价于 `python cn_probe.py` + 暂停）。

终端工具里 `[6] 国内平台` 直接调这个脚本。

## 七、结果目录

`out/<用户名>/<用户名>_cn.csv`，列：`username,platform,backend,status,url,note`。
同一个名字重跑，旧文件自动进 `_history/<mtime>_<原名>`。

## 八、验证记录（全部实跑）

| 测试 | 结果 |
|---|---|
| `py_compile cn_probe.py` | 通过 |
| `cn_probe.py ahbei` | 30 平台 / 28.6s / 命中 **7**：B站(mid=97689110)、CSDN、微博(u/1650306337)、抖音、知乎、网易云音乐(uid=13413520074)、豆瓣 |
| `cn_probe.py zzqx9v7k2m4p`（假名反例） | 30 平台 / 27.1s / 命中 **0**，直连层正确判未注册、搜索层正确判未收录，**零误报** |
| `cn_probe.py ahbei --only 豆瓣,B站` | 只跑 2 个，2.4s |

已知细节：`ahbei` 在豆瓣的显示名是「阿北」；抖音命中标题是「AHbei的抖音」（大小写不同，靠 `.lower()` 匹配）。

## 九、注意

- `data_cn.json` 是当前安装的 sherlock 的快照。升级 sherlock 后要重新生成（复制官方 `data.json`，再 update 进 Douban / Cnblogs）。
- 搜索层依赖 Bing 的索引质量，冷门用户名会大面积「?未知」，这是搜索方案的固有上限，不是 bug。
- 浏览器层用的是系统 Edge，Win10/11 自带；换机器如果没 Edge，Playwright 会退回内置 chromium（首次要 `playwright install chromium`）。
- 全部探测都是**公开页面的存在性检查**，不涉及登录态、不传任何账号密码。
