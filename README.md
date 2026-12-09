# pku-venue-grabber

北大智慧场馆（epe.pku.edu.cn）场地预约的自动化脚本，个人学习项目。

到点自动轮询余量、按顺序尝试多个（时间, 场地）目标、自动处理请求签名与行为验证码；下单成功（拿到 `tradeNo`）后打印支付页链接并停止，**不代为支付**。

## 工作原理（简述）

- 站点前端为 Vue2 SPA，接口在 `https://epe.pku.edu.cn/venue-server`。
- 所有请求带 `app-key` / `timestamp` / `sign` 三个头，`sign = MD5(secret + path + 排序后的参数键值 + timestamp + " " + secret)`。
- 登录态是 localStorage 里的 `dataSix`（一段 access_token），请求时放在 `cgAuthorization` 头里。
- 下单需要先完成“点选文字”行为验证码（`/api/captcha/get` 取图 → `/api/captcha/check` 校验），校验通过后得到 `captchaVerification` / `captchaToken` 一并提交。
- 验证码只能一次性使用，因此本脚本在开抢前先把验证码做掉，12:00 整抢跑时直接使用。
- 默认开启**全自动识别**（基于开源项目 Text_select_captcha v8，纯 ONNX，本地推理）：识别失败会自动换一张重试，连续失败 8 次才回退到人工点击窗口。实测 16 张真实验证码 15 张一次通过（93.8%）。

脚本内所有加密/签名逻辑均按前端混淆代码 1:1 复刻，不修改也不绕过验证码本身。

## 安装

```bash
pip install -r requirements.txt
```

## 配置

```bash
cp config.example.py config.py   # Windows: copy config.example.py config.py
```

编辑 `config.py`：

| 字段 | 说明 |
| --- | --- |
| `ACCESS_TOKEN` | **必填**。浏览器登录场馆后，F12 → Console 执行 `localStorage.getItem("dataSix")`，复制返回值 |
| `PHONE` | 预约手机号，留空则用账号默认手机号 |
| `VENUE_SITE_ID` | `60` = 邱德拔羽毛球馆，`61` = 乒乓球厅 |
| `DATE_OFFSET_DAYS` | 预约“今天 + N 天”的场地，每天 12:00 抢大后天即 `3` |
| `TARGETS` | 按顺序尝试的 `(时间段, 场地名)` 列表，如 `("18:00-19:00", "3号")` |
| `CAPTCHA_MODE` | `auto` 按服务端要求判断；`on` 强制；`off` 跳过 |
| `USE_AUTO_SOLVER` | 是否全自动识别验证码（默认 `True`） |
| `AUTO_SOLVER` | `ts` = Text_select_captcha v8（默认，需先部署，见下文）；`ddddocr` = 旧方案 |
| `AUTO_MIN_MARGIN` | 低于该置信度视为识别失败、换图重试（默认 `0.10`） |
| `AUTO_FALLBACK_AFTER` | 连续失败多少次后回退人工点击（默认 `8`） |
| `AUTO_RETRY_GAP` | 失败换图重试间隔秒数（默认 `2.0`） |
| `PRE_SOLVE_SECONDS` | 开抢前多少秒准备验证码（默认 30） |
| `PRE_SOLVE_COUNT` | 预做几次验证码（默认 1，几秒内可连续做多次备用） |

> `config.py` 已加入 `.gitignore`，不会被提交。请勿把 token 或手机号写进其他文件。

## 使用

12:00 前 2~3 分钟启动：

```bash
python grab.py
```

- 默认无需人工干预：开抢前 30 秒自动完成人机验证；识别失败会自动换一张重试（连续失败 8 次才会弹出人工点击窗口）。
- 12:00 起脚本自动轮询，发现目标空闲立即下单。
- 成功后会打印类似
  `https://epe.pku.edu.cn/venue/venue-reservation/<订单号>?tradeNo=<流水号>`
  的链接，在已登录的浏览器里打开并自行支付即可。脚本随即退出。
- 可以提前任意时间启动（如 11:50）：脚本会先等待，12:00 前 30 秒才弹出验证码；目标日期尚未开放时持续轮询，开放后按当天数据立即尝试，不会用其他日期顶替。
- 如果 `TARGETS` 全部被抢光/不可约，脚本会自动退出（提示音 + 提示修改配置），不会空等到时限。

如果第一个目标被抢走，脚本会自动尝试下一个；需要新的验证码时会自动再识别一次（也可通过 `PRE_SOLVE_COUNT` 提前多备几次）。

退出码：`0` 成功、`1` 超过时限、`2` 登录/接口错误、`3` 目标全部不可约。

## 常见问题

- **提示登录状态失效**：token 过期（一般数天），重新从浏览器复制 `dataSix`。
- **找不到时间段/场地**：`TARGETS` 里写的是页面显示的名字，如 `"12:00-13:00"`、`"15号"`；启动时会打印可选值。
- **目标日期未开放**：开抢前查询“今天+3”可能报错，脚本会改用今天的场次数据校验场地名称（时间段 id 每天不同，下单时总按目标日期当天的数据解析），不会预约其他日期，属正常现象。
- **验证码窗口无响应**：自动识别连续失败回退人工点击时，需在带桌面的环境运行（tkinter）。

## 全自动验证码识别（默认开启）

本项目的点选验证码提示字不在图片里（接口单独返回 `wordList`），无法直接套用现成模型。做法是：

- 用 [Text_select_captcha](https://github.com/MgArcher/Text_select_captcha)（v8，纯 ONNX Runtime，无需 PyTorch）的 YOLO 检测器找出图上的场景字；
- 把 3 个提示字渲染成“白底黑字”小图（该模型提示字的训练形态），与场景字一起送入它的 encoder 做**字形相似度匹配**（不做字符分类），再全局最优一一分配；
- 按提示字顺序换算成 310×155 点击坐标。

### 部署

```bash
git clone --depth 1 https://github.com/MgArcher/Text_select_captcha.git vendor/Text_select_captcha
python -m pip install -r requirements.txt   # 额外安装 onnxruntime / pillow
```

模型权重（约 17.5 MB）随仓库提供，无需额外下载。也可以 clone 到相邻目录，或用环境变量 `TS_CAPTCHA_ROOT` 指定路径。

### 实测与回退

- 2026-12 实测：16 张真实验证码，自动识别产出 16/16，服务端校验通过 15/16（93.8%，95% CI 71.7%~98.9%），单张耗时约 100~200 ms（CPU）。
- 识别失败（含低置信、坐标异常）会自动换一张重试，默认间隔 2 秒；连续失败 8 次才回退到人工点击窗口（`AUTO_FALLBACK_AFTER` 可调）。
- 服务端对验证码发放有限流（`[250]`，连发约 8 张后冷却 ~1 分钟），脚本会自动等待冷却后继续。
- 复测工具：`python captcha_eval.py [样本数] [间隔秒] [ddddocr|ts]`。注意间隔不要小于 10 秒，否则会触发限流、浪费样本。

> 旧的 ddddocr 方案（`AUTO_SOLVER = "ddddocr"`）保留作对照：实测端到端仅 ~31%，不推荐使用。

## 免责声明

- 本项目仅供个人学习 Python 网络编程与前端逆向，请仅用于预约自己账号的场地。
- 请遵守学校场馆的预约规则；因使用本脚本产生的一切后果由使用者自行承担。
- 本项目不包含任何学校系统源码或用户个人数据。

## 目录

```
grab.py          主流程：预检 -> 预做验证码 -> 轮询 -> 下单
venue_api.py     签名、登录态与接口封装
captcha_ui.py    验证码点选窗口（tkinter，自动识别失败时的回退）
captcha_auto2.py 全自动识别（Text_select_captcha v8 字形匹配，默认）
captcha_auto.py  旧的 ddddocr 自动识别（AUTO_SOLVER="ddddocr" 时使用）
captcha_eval.py  识别率实测工具（抓真实样本 -> 识别 -> 服务端校验）
config.example.py  配置模板（config.py 为本地私有配置）
```
