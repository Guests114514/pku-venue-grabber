# -*- coding: utf-8 -*-
"""北大智慧场馆自动抢场脚本（个人学习用途）。

流程：
  1. 预检登录态与场地数据，解析 config.TARGETS 中的（时间, 场地）
  2. 开抢前 PRE_SOLVE_SECONDS 秒弹出人机验证，通常只需完成一次
  3. 到点后轮询余量，发现目标空闲立即下单
  4. 拿到 tradeNo 即成功，打印支付页链接后退出（不代付）
"""
import base64
import importlib
import json
import sys
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from venue_api import VenueClient, VenueError, aes_ecb_base64, encrypt_order_pin

ROOT = Path(__file__).resolve().parent
CAPTCHA_DUMP = ROOT / "captcha_debug"

TAKEN_HINTS = ("已被", "已订", "售罄", "占用", "约满", "已满", "满了", "手慢", "抢")


def log(message):
    print(f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] {message}", flush=True)


def load_cfg():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    return importlib.import_module("config")


def wait_until(timestamp):
    while True:
        remain = timestamp - time.time()
        if remain <= 0:
            return
        time.sleep(min(remain, 0.2))


def gen_client_uid():
    path = ROOT / ".client_uid"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    uid = "point-" + str(uuid.uuid4())
    path.write_text(uid, encoding="utf-8")
    return uid


# ---------- 数据解析 ----------

def norm_hm(value):
    text = str(value or "")
    return text[:5] if len(text) >= 5 else text


def norm_space(value):
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits or str(value or "")


def to_number(value):
    if value is None:
        return None
    if isinstance(value, int):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def iter_spaces(grid):
    for _, spaces in (grid.get("reservationDateSpaceInfo") or {}).items():
        for space in spaces or []:
            yield space


def parse_grid(grid):
    times = {}
    for slot in grid.get("spaceTimeInfo") or []:
        times[str(slot.get("id"))] = (norm_hm(slot.get("beginTime")), norm_hm(slot.get("endTime")))
    spaces = list(iter_spaces(grid))
    return times, spaces


def resolve_targets(grid, targets):
    times, spaces = parse_grid(grid)
    resolved = []
    for time_str, space_name in targets:
        try:
            begin, end = [norm_hm(part) for part in str(time_str).split("-")]
        except ValueError:
            raise SystemExit(f"时间格式应为 HH:MM-HH:MM：{time_str}")
        time_id = next((tid for tid, span in times.items() if span == (begin, end)), None)
        if time_id is None:
            available = sorted({span for span in times.values()})
            raise SystemExit(f"找不到时间段 {time_str}；可选：{available}")

        want = norm_space(space_name)
        space = next((sp for sp in spaces if norm_space(sp.get("spaceName")) == want), None)
        if space is None:
            names = sorted({str(sp.get("spaceName")) for sp in spaces})
            raise SystemExit(f"找不到场地 {space_name}；可选：{names}")

        cell = space.get(time_id) or space.get(str(time_id)) or {}
        resolved.append(
            {
                "begin": begin,
                "end": end,
                "time_id": time_id,
                "space_id": str(space.get("id")),
                "space_name": space.get("spaceName"),
                "fee": to_number(cell.get("orderFee")),
            }
        )
    return resolved


def find_cell(grid, target):
    for space in iter_spaces(grid):
        if str(space.get("id")) == target["space_id"]:
            return space.get(target["time_id"]) or space.get(str(target["time_id"]))
    return None


def is_free(cell):
    return bool(cell) and cell.get("reservationStatus") == 1


def need_captcha(grid, cfg):
    mode = getattr(cfg, "CAPTCHA_MODE", "auto")
    if mode == "on":
        return True
    if mode == "off":
        return False
    value = (grid.get("orderParamView") or {}).get("isCaptchaCheck")
    return value in (1, True)


def pick_phone(grid, cfg):
    phone = (getattr(cfg, "PHONE", "") or "").strip()
    if phone:
        return phone
    return (grid.get("orderParamView") or {}).get("phone")


# ---------- 验证码 ----------

def solve_captcha(client, client_uid, cfg):
    """获取验证码 -> 点击 -> 校验，返回 (captchaVerification, captchaToken)。"""
    from captcha_ui import CaptchaCancelled, pick_points_gui

    use_auto = bool(getattr(cfg, "USE_AUTO_SOLVER", False))
    auto_attempts = 0
    while True:
        data = client.captcha_get(client_uid) or {}
        if data.get("repCode") != "0000":
            raise SystemExit(f"获取验证码失败：repCode={data.get('repCode')} msg={data.get('repMsg')}")
        rep = data.get("repData") or {}
        token, secret = rep.get("token"), rep.get("secretKey")
        words = rep.get("wordList") or []
        image = base64.b64decode(rep.get("originalImageBase64") or "")
        if not (token and secret and words and image):
            raise SystemExit("验证码响应缺少字段")

        CAPTCHA_DUMP.mkdir(exist_ok=True)
        stamp = int(time.time() * 1000)
        (CAPTCHA_DUMP / f"{stamp}.png").write_bytes(image)
        (CAPTCHA_DUMP / f"{stamp}.json").write_text(
            json.dumps(words, ensure_ascii=False), encoding="utf-8"
        )

        points = None
        if use_auto and auto_attempts < 2:
            from captcha_auto import auto_solve_click_word

            points = auto_solve_click_word(image, words)
            if points:
                log("自动识别完成，正在校验…")

        if not points:
            try:
                points = pick_points_gui(image, words)
            except CaptchaCancelled as exc:
                raise SystemExit(str(exc))

        point_str = json.dumps(
            [{"x": x, "y": y} for x, y in points], separators=(",", ":")
        )
        check = client.captcha_check(aes_ecb_base64(point_str, secret), token) or {}
        if check.get("repCode") == "0000":
            verification = aes_ecb_base64(token + "---" + point_str, secret)
            return verification, token

        auto_attempts += 1
        log(f"人机验证未通过（repCode={check.get('repCode')}），重新获取…")


# ---------- 下单 ----------

def build_submit_body(site_id, date_str, grid, target, phone, cred):
    items = [{"spaceId": target["space_id"], "timeId": target["time_id"]}]
    dates = grid.get("reservationDateList") or [date_str]
    body = {
        "reservationOrderJson": json.dumps(items, ensure_ascii=False, separators=(",", ":")),
        "reservationDate": date_str,
        "weekStartDate": dates[0],
        "reservationType": -1,  # RESERVATION_TYPE.COMMON（半场），前端默认值
        "totalAmt": None,
        "orderPrice": target["fee"],
        "orderPin": encrypt_order_pin(500, 400),
        "venueSiteId": site_id,
        "phone": phone,
    }
    if cred:
        body["captchaVerification"], body["captchaToken"] = cred
    return body


def fetch_reference_grid(client, site_id, date_str, advance_days):
    """目标日期未开放时，改用窗口内最后一天的数据来解析场地编号。"""
    try:
        return client.day_info(site_id, date_str)
    except VenueError as exc:
        if exc.code in (408, 406, 401):
            raise
        if advance_days and advance_days >= 2:
            fallback = (date.today() + timedelta(days=advance_days - 1)).isoformat()
            log(f"目标日期尚未开放（{exc.message or exc.code}），改用 {fallback} 的场次数据")
            return client.day_info(site_id, fallback)
        raise


# ---------- 主流程 ----------

def run():
    cfg = load_cfg()

    token = (getattr(cfg, "ACCESS_TOKEN", "") or "").strip()
    if not token:
        log("请先在 config.py 中填写 ACCESS_TOKEN（浏览器 localStorage 的 dataSix 值）")
        return 2

    site_id = int(cfg.VENUE_SITE_ID)
    date_str = (date.today() + timedelta(days=int(cfg.DATE_OFFSET_DAYS))).isoformat()
    hour, minute, second = [int(x) for x in str(cfg.START_AT).split(":")]
    start = datetime.combine(date.today(), datetime.min.time()).replace(
        hour=hour, minute=minute, second=second
    )
    start_ts = start.timestamp()
    if start_ts < time.time():
        log(f"开抢时间 {cfg.START_AT} 已过，将立即开始尝试（目标日期 {date_str}）")

    client = VenueClient(token)
    client_uid = gen_client_uid()

    log(f"目标：场地 {site_id}，日期 {date_str}，开抢 {cfg.START_AT}")
    base = client.day_info(site_id, date.today().isoformat())
    advance_days = int(base.get("advanceReservationDays") or 0)
    log(f"登录态正常；该场馆可提前预约 {advance_days} 天")

    # 提前准备：解析目标、预做人机验证
    prep_ts = start_ts - float(getattr(cfg, "PRE_SOLVE_SECONDS", 30))
    if time.time() < prep_ts:
        log("等待进入准备阶段…")
        wait_until(prep_ts)

    grid = fetch_reference_grid(client, site_id, date_str, advance_days)
    targets = resolve_targets(grid, cfg.TARGETS)
    phone = pick_phone(grid, cfg)
    captcha_required = need_captcha(grid, cfg)
    log(
        "目标列表："
        + "，".join(f"{t['space_name']} {t['begin']}-{t['end']}" for t in targets)
    )
    if phone:
        log(f"预约手机号：{phone[:3]}****{phone[-4:]}")
    log(f"人机验证：{'需要' if captcha_required else '不需要'}")

    creds = []
    if captcha_required:
        count = max(1, int(getattr(cfg, "PRE_SOLVE_COUNT", 1)))
        for index in range(count):
            log(f"请完成人机验证（{index + 1}/{count}）")
            creds.append(solve_captcha(client, client_uid, cfg))
        log("人机验证已就绪，等待开抢…")

    wait_until(start_ts + float(getattr(cfg, "SUBMIT_DELAY", 0.3)))

    poll_interval = float(getattr(cfg, "POLL_INTERVAL", 0.5))
    request_gap = float(getattr(cfg, "REQUEST_GAP", 2.0))
    max_attempts = max(1, int(getattr(cfg, "MAX_ATTEMPTS_PER_TARGET", 2)))
    # 迟到启动（开抢时间已过）时也至少保留完整的尝试窗口
    deadline = max(start_ts, time.time()) + float(getattr(cfg, "HARD_DEADLINE_MINUTES", 10)) * 60

    attempts = [0] * len(targets)
    dead = [False] * len(targets)

    while time.time() < deadline:
        try:
            grid = client.day_info(site_id, date_str)
        except VenueError as exc:
            if exc.code in (408, 406, 401):
                log("登录状态失效，请更新 config.py 里的 ACCESS_TOKEN")
                return 2
            log(f"查询失败（{exc.message or exc.code}），继续轮询")
            time.sleep(poll_interval)
            continue

        phone = pick_phone(grid, cfg) or phone
        for index, target in enumerate(targets):
            if dead[index] or attempts[index] >= max_attempts:
                continue
            cell = find_cell(grid, target)
            if not is_free(cell):
                continue

            if creds:
                cred = creds.pop(0)
            elif captcha_required:
                log("本轮验证码已用完，需要再完成一次")
                cred = solve_captcha(client, client_uid, cfg)
            else:
                cred = None

            attempts[index] += 1
            log(f"尝试 {target['space_name']} {target['begin']}-{target['end']}（第 {attempts[index]} 次）")
            try:
                resp = client.order_submit(
                    build_submit_body(site_id, date_str, grid, target, phone, cred)
                )
            except VenueError as exc:
                if exc.code in (408, 406, 401):
                    log("登录状态失效，请更新 config.py 里的 ACCESS_TOKEN")
                    return 2
                message = exc.message or ""
                log(f"未成功：{message or exc.code}")
                if any(hint in message for hint in TAKEN_HINTS):
                    dead[index] = True
                    log(f"该场次已被他人抢先，跳过 {target['space_name']}")
                time.sleep(request_gap)
                continue

            if resp and resp.get("tradeNo"):
                order_id = resp.get("id") or resp.get("orderId") or ""
                url = f"https://epe.pku.edu.cn/venue/venue-reservation/{order_id}?tradeNo={resp['tradeNo']}"
                print()
                print("=" * 64)
                print("抢场成功！订单已提交，请在浏览器中打开以下链接完成支付：")
                print(url)
                print("=" * 64)
                print()
                log("脚本到此结束，不处理支付")
                try:
                    import winsound

                    for _ in range(3):
                        winsound.Beep(1500, 250)
                        winsound.Beep(1000, 150)
                except Exception:
                    pass
                return 0

            log(f"响应异常（无 tradeNo）：{resp}")
            time.sleep(request_gap)

        time.sleep(poll_interval)

    log("超过时限仍未抢到")
    return 1


def main():
    try:
        return run()
    except KeyboardInterrupt:
        log("已手动中断")
        return 130
    except SystemExit as exc:
        if exc.code not in (None, 0):
            log(str(exc))
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
