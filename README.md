# sherlock-cn

> **Sherlock 的中文终端版 + 国内 30 个平台的用户名探测**

[Sherlock](https://github.com/sherlock-project/sherlock) 能横扫 400+ 个国外站点，但中国大陆平台几乎没有覆盖（官方 482 站里只有 Gitee 一个）。
这个项目补上了这块：**30 个国内平台**，按「能直连就直连、直连不行上浏览器、浏览器也被挡就走搜索引擎索引」三层兜底，外加一个中文终端界面。

---

## ⚠️ 关于本项目

- **代码由 [DeepSeek](https://www.deepseek.com/) 编写**（AI 生成，经本地实机逐项验证）。
- 本项目是 [sherlock-project/sherlock](https://github.com/sherlock-project/sherlock) 的**二次开发（fork + 独立扩展）**，不是官方项目，与上游作者无关。
- 没有修改上游任何代码：扩展以**独立脚本**（`cn_probe.py`）+ **独立站点表**（`data_cn.json`）的形式存在，上游升级不受影响。

---

## 为什么需要它

大陆平台的反爬策略各不相同，只靠 HTTP 状态码判断行不通：

| 情况 | 例子 | HTTP 直探的结果 |
|---|---|---|
| 静态页，状态码有意义 | 豆瓣、Gitee、博客园 | ✅ 200 / 404 可判 |
| 纯 SPA，永远返回 200 | 掘金、语雀、即刻 | ❌ 全 200，无法区分 |
| 登录墙 | 小红书、快手、雪球 | ❌ 只给"登录后查看" |
| 人机验证 | 花瓣（EdgeOne）、CSDN（521） | ❌ 直接拦掉 |
| 存在与否都 403 | 知乎网页版 | ❌ 无差异 |

所以必须是三层。

---

## 三层探测架构

| 层 | 手段 | 平台数 | 耗时 |
|---|---|---|---|
| **L1 直连** | `requests` + 桌面 UA，看 200/404 | 6 | 1~2s |
| **L2 浏览器** | Playwright 驱动**系统自带 Edge**，读 DOM 判定 | 3 | 3~4s each |
| **L3 搜索** | Playwright 开 Bing，搜 `"名字"`，按域名归属到平台 | 21 | 一次约 3s 覆盖全部 |

L2/L3 复用同一个浏览器实例，不需要下载 Chromium（`channel="msedge"` 直接调用系统 Edge）。

### 平台清单

**L1 直连（6）**：豆瓣、Gitee、博客园、CSDN、B站（搜索 API）、网易云音乐（搜索 API）

**L2 浏览器（3）**：知乎、微博、简书

**L3 Bing 搜索（21）**：小红书、抖音、快手、雪球、酷安、虎扑、花瓣、语雀、即刻、百度贴吧、今日头条、站酷、少数派、思否、51CTO、开源中国、腾讯云社区、阿里云开发者、V2EX、InfoQ、掘金

---

## 快速开始

```bash
# 1. 安装
pip install sherlock-project==0.16.2 playwright requests

# 2. 跑
python cn_probe.py 你的用户名
```

Windows 用户可以直接双击 `cn_probe.bat`（带 UTF-8 和暂停），或者 `run.bat` 进入交互菜单。

### 命令行

```bash
python cn_probe.py ahbei                       # 全量 30 平台，约 30~50s
python cn_probe.py 张三 李四                    # 多个用户名
python cn_probe.py ahbei --only 豆瓣,微博,知乎    # 只查指定平台（模糊匹配）
python cn_probe.py ahbei --no-browser          # 只跑直连/API，约 2s
python cn_probe.py ahbei --deep                # 深度搜索：对未命中平台逐个再查（+30s）
python cn_probe.py ahbei --width 100           # 指定表格宽度
python cn_probe.py ahbei --headful             # 显示浏览器窗口，便于调试
python cn_probe.py -p socks5://127.0.0.1:7890 ahbei
```

### 交互菜单（`run.bat`）

```
[1] 快速扫描    24 个主流站点
[2] 全站扫描    484 站（官方 482 + 豆瓣 + 博客园）
[3] 自定义      只扫指定站点
[4] 设置        超时 / 代理 / NSFW / 导出
[5] 历史结果    按用户名分目录
[6] 国内平台    调用 cn_probe.py 的三层探测
```

### 直接用上游 sherlock + 扩展站点表

```bash
sherlock ahbei --json data_cn.json --site Douban --site Gitee --site Cnblogs --print-all --csv
```

---

## 输出

```
out/
└─ <用户名>/
   ├─ <用户名>.csv        # sherlock 结果
   ├─ <用户名>.txt        # 只含命中链接
   ├─ <用户名>_cn.csv     # 国内平台结果（username,platform,backend,status,url,note）
   └─ _history/           # 同名重复扫描时旧结果自动归档
```

状态含义：

| 显示 | 含义 |
|---|---|
| ✓存在 | 确认存在，附完整链接 |
| ✗未注册 | 直连/浏览器层确认不存在（如 `HTTP 404`） |
| ?未知 | 平台风控、限流、或搜索引擎未收录 |

**`?未知` 不等于没注册。** 大量平台（小红书/快手/掘金等）的个人主页在登录墙后、不被搜索引擎索引，这类只能标未知。

---

## 已知限制

- **L3 依赖 Bing 索引质量。** 冷门用户名会大面积 `?未知`，这是搜索方案的固有上限。
- **Bing 偶尔返回空结果页**（连续请求被限流）。脚本会自动重试一次；仍为空会明确提示，不会假装"没注册"。
- **`site:域名 名字` 这种查询在 Bing 上无效**——实测返回该站任意结果，与名字无关，会造假阳性。所以本项目的判定条件是「域名属于该平台 **且** 标题或链接含名字」。
- **同名实体干扰。** 用户名若同时是品牌名/域名，个人页会被商业页面挤掉，搜不到。
- 所有探测都只访问**公开页面**，不使用任何登录态、不传账号密码。

---

## 目录结构

```
sherlock-cn/
├─ cn_probe.py       # 三层国内平台探测器（核心扩展）
├─ cn_probe.bat      # Windows 双击启动
├─ sherlock_term.py  # 中文终端界面
├─ run.bat           # 终端界面启动器
├─ data_cn.json      # 484 站站点表（官方 482 + 豆瓣 + 博客园）
├─ requirements.txt
├─ LICENSE
└─ out/              # 运行后生成
```

---

## 致谢

- 上游项目：[sherlock-project/sherlock](https://github.com/sherlock-project/sherlock)（MIT）
- 站点表机制、判定框架均来自上游
- 国内平台的三层适配、终端界面由 DeepSeek 生成并逐项实机验证

## License

MIT，见 [LICENSE](LICENSE)。保留上游原始版权声明。

---

> 仅用于公开信息的自查与安全研究。请勿用于骚扰、跟踪或任何侵犯他人隐私的用途。
