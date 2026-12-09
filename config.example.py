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

# 开抢前多少秒弹出人机验证（正常情况下整场只需完成这一次）
PRE_SOLVE_SECONDS = 30

# 提前准备好的验证码数量；1 表示只做一次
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

# 实验性：用 ddddocr 自动识别验证码（需 pip install ddddocr pillow），失败自动回退人工
USE_AUTO_SOLVER = False
