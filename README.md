# pku-venue-grabber

北大智慧场馆（epe.pku.edu.cn）场地预约的自动化脚本，个人学习项目。

到点自动轮询余量、按顺序尝试多个（时间, 场地）目标、自动处理请求签名与行为验证码；下单成功（拿到 `tradeNo`）后打印支付页链接并停止，**不代为支付**。

## 工作原理（简述）

- 站点前端为 Vue2 SPA，接口在 `https://epe.pku.edu.cn/venue-server`。
- 所有请求带 `app-key` / `timestamp` / `sign` 三个头，`sign = MD5(secret + path + 排序后的参数键值 + timestamp + " " + secret)`。
- 登录态是 localStorage 里的 `dataSix`（一段 access_token），请求时放在 `cgAuthorization` 头里。
- 下单需要先完成“点选文字”行为验证码（`/api/captcha/get` 取图 → `/api/captcha/check` 校验），校验通过后得到 `captchaVerification` / `captchaToken` 一并提交。
- 验证码只能一次性使用，因此本脚本在开抢前先把验证码做掉，12:00 整抢跑时直接使用，正常情况下**整场只需人工点一次验证码**。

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
| `PRE_SOLVE_SECONDS` | 开抢前多少秒弹出验证码（默认 30） |
| `PRE_SOLVE_COUNT` | 预做几次验证码（默认 1，几秒内可连续做多次备用） |

> `config.py` 已加入 `.gitignore`，不会被提交。请勿把 token 或手机号写进其他文件。

## 使用

12:00 前 2~3 分钟启动：

```bash
python grab.py
```

- 按提示完成一次人机验证（点选 3 个字）。
- 12:00 起脚本自动轮询，发现目标空闲立即下单。
- 成功后会打印类似
  `https://epe.pku.edu.cn/venue/venue-reservation/<订单号>?tradeNo=<流水号>`
  的链接，在已登录的浏览器里打开并自行支付即可。脚本随即退出。

如果第一个目标被抢走，脚本会自动尝试下一个；此时需要再点一次验证码（可通过 `PRE_SOLVE_COUNT` 提前多备几次）。

## 常见问题

- **提示登录状态失效**：token 过期（一般数天），重新从浏览器复制 `dataSix`。
- **找不到时间段/场地**：`TARGETS` 里写的是页面显示的名字，如 `"12:00-13:00"`、`"15号"`；启动时会打印可选值。
- **目标日期未开放**：开抢前查询“今天+3”可能报错，脚本会自动用窗口内最后一天的数据解析场地编号，属正常现象。
- **验证码窗口无响应**：需在带桌面的环境运行（tkinter）。

## 可选：验证码自动识别（实验性）

`pip install ddddocr pillow` 后把 `config.py` 里的 `USE_AUTO_SOLVER` 改为 `True`。

自动识别为通用模型（检测字符框 + 单字 OCR + 按序匹配），对本站点样式不保证成功率；识别失败会自动回退到人工点击。验证码图片会保存在 `captcha_debug/`，可用于评估/训练自己的模型。

## 免责声明

- 本项目仅供个人学习 Python 网络编程与前端逆向，请仅用于预约自己账号的场地。
- 请遵守学校场馆的预约规则；因使用本脚本产生的一切后果由使用者自行承担。
- 本项目不包含任何学校系统源码或用户个人数据。

## 目录

```
grab.py          主流程：预检 -> 预做验证码 -> 轮询 -> 下单
venue_api.py     签名、登录态与接口封装
captcha_ui.py    验证码点选窗口（tkinter）
captcha_auto.py  可选的 ddddocr 自动识别
config.example.py  配置模板（config.py 为本地私有配置）
```
