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

# 目标组列表：按顺序尝试，每组 1~2 个 (时间段, 场地名)，组内各项拼成一个订单提交
# （一个订单只做一次人机验证；同一组内一个时间段只能出现一次）
# 任意一组下单成功即结束（实测服务器限制：存在未支付订单时不能提交新订单），
# 后面的组是“前面抢不到时的备选”，把最想要的放最前面
# 时间格式 HH:MM-HH:MM；场地名与页面显示一致（如 "3号"）
# 例：第一组抢两片（14:00 的 14号 + 15:00 的 15号，拼一单），第二组单独抢一片
TARGETS = [
    [("14:00-15:00", "14号"), ("15:00-16:00", "15号")],
    [("20:00-21:00", "15号")],
]

# 验证码模式：auto 按服务器要求自动判断；on 强制；off 跳过
CAPTCHA_MODE = "auto"

# 全自动识别验证码（推荐）：失败自动换一张重试，连续失败若干次才回退人工点击
USE_AUTO_SOLVER = True
# ts = Text_select_captcha v8（需按 README 部署，clone 到 vendor/ 或用 TS_CAPTCHA_ROOT 指定）
# onnx = 自训求解器（pku-venue-captcha 项目，低置信自动回退 ts，再不行转人工）
# ddddocr = 旧方案（准确率低，仅作兜底参考）
AUTO_SOLVER = "onnx"
# 低于该置信度（margin）视为识别失败，换图重试（ts 语义）
AUTO_MIN_MARGIN = 0.10
# onnx 分支的最低余弦相似度，低于该值回退 ts。
# 真机 200 张实测：错误与相似度几乎无关（失败样本 0.46/0.64），高阈值只会白换图；
# 0.2 仅作病态错配地板（曾见 -0.205 反相关样本）。
AUTO_ONNX_MIN_SIM = 0.2
# 自训求解器项目根目录（含 src/solve.py 与 models/）。
# 留空则依次查找环境变量 CAPTCHA_SOLVER_ROOT、vendor/pku-venue-captcha、相邻目录 ../pku-venue-captcha
CAPTCHA_SOLVER_ROOT = ""
# 连续失败多少次后转人工点击
AUTO_FALLBACK_AFTER = 8
# 识别失败后换一张重试的间隔（秒）
AUTO_RETRY_GAP = 2.0

# 验证码校验通过后、用于下单前的稳定等待（秒）。
# 实测校验后立刻提交订单会报“验证码非法校验”（<1 秒必失败、≥3 秒成功）
CAPTCHA_SETTLE_SECONDS = 3.0

# 开抢前多少秒准备人机验证
PRE_SOLVE_SECONDS = 30

# 提前准备好的验证码数量（默认 2）：多备一张兜底——
# 提交时预解凭据若被服务器偶发拒绝（“验证码没有通过”），可立即换备用凭据重提，
# 无需现解等待；预解好的凭据到开抢时刻已远超“稳定间隔”，可直接使用
PRE_SOLVE_COUNT = 2

# 开抢后延迟多少秒才允许第一次下单（等服务器把场次放出来）
SUBMIT_DELAY = 0.3

# 余量轮询间隔（秒）
POLL_INTERVAL = 0.5

# 两次下单尝试之间至少间隔（秒）
REQUEST_GAP = 2.0

# 每个目标（片）最多提交几次
MAX_ATTEMPTS_PER_TARGET = 2

# 到点后多少分钟内仍然继续尝试
HARD_DEADLINE_MINUTES = 10

# 开抢后的宽限期（秒）：期间即使目标全部不可约也继续轮询，
# 防止服务器刚释放场地、数据尚未就绪时被误判为“已抢光”而提前退出
SOLD_OUT_GRACE_SECONDS = 90
