# -*- coding: utf-8 -*-
"""配置模板：复制为 config.py 后填写。

config.py 已加入 .gitignore，不会被提交；请勿把真实 token 写进本文件。
"""

# 登录态：浏览器登录后，控制台执行 localStorage.getItem("dataSix") 复制其值
ACCESS_TOKEN = ""

# 预约手机号；留空则使用服务器返回的默认手机号
PHONE = ""

# 场馆编号：60 = 邱德拔体育馆羽毛球馆，61 = 邱德拔体育馆乒乓球厅
VENUE_SITE_ID = 60

# 抢"今天 + N 天"的场地（12:00 开抢大后天，即 N=3）
DATE_OFFSET_DAYS = 3

# 开抢时刻（每天中午 12:00）
START_AT = "12:00:00"

# 目标列表：按顺序尝试，元素为 (时间段, 场地名)
# 时间格式 HH:MM-HH:MM；场地名与页面显示一致（如 "3号"）
TARGETS = [
    ("18:00-19:00", "3号"),
    ("19:00-20:00", "3号"),
    ("18:00-19:00", "5号"),
]

# 验证码模式：auto 按服务器要求自动判断；on 强制；off 跳过
CAPTCHA_MODE = "auto"

# 全自动识别验证码（推荐）：失败自动换一张重试，连续失败若干次才回退人工点击
USE_AUTO_SOLVER = True
# ts = Text_select_captcha v8（默认，准确率最高；需按 README 部署，clone 到 vendor/ 或用 TS_CAPTCHA_ROOT 指定）
# ddddocr = 旧方案（准确率低，仅作兜底参考）
AUTO_SOLVER = "ts"
# 低于该置信度（margin）视为识别失败，换图重试
AUTO_MIN_MARGIN = 0.10
# 连续失败多少次后转人工点击
AUTO_FALLBACK_AFTER = 8
# 识别失败后换一张重试的间隔（秒）
AUTO_RETRY_GAP = 2.0

# 开抢前多少秒准备人机验证
PRE_SOLVE_SECONDS = 30

# 提前准备好的验证码数量；1 表示只做一次（自动识别下多备几张成本很低）
PRE_SOLVE_COUNT = 1

# 开抢后延迟多少秒才允许第一次下单（等服务器把场次放出来）
SUBMIT_DELAY = 0.3

# 余量轮询间隔（秒）
POLL_INTERVAL = 0.5

# 两次下单尝试之间至少间隔（秒）
REQUEST_GAP = 2.0

# 每个目标最多尝试几次
MAX_ATTEMPTS_PER_TARGET = 2

# 到点后多少分钟内仍然继续尝试
HARD_DEADLINE_MINUTES = 10
