# -*- coding: utf-8 -*-
"""北大智慧场馆自动抢场脚本（个人学习用途）。

流程：
  1. 预检登录态与场地数据，解析 config.TARGETS 目标组（每组 1~2 片，同一订单提交）
  2. 开抢前 PRE_SOLVE_SECONDS 秒准备人机验证：默认自动识别，
     失败自动换一张重试，连续失败若干次才回退到人工点击
  3. 到点后按组轮询余量，本组任一片空闲即组单下单（一单一次验证码）；
     任意一组下单成功即打印该单支付链接并结束（服务器限制：存在未支付订单时不能新下单），
     全部无望时自动退出提醒改配置
  4. 拿到 tradeNo 即结束（不代付）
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


def log(message):
    print(f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] {message}", flush=True)


def beep(count=3):
    try:
        import winsound

        for _ in range(count):
            winsound.Beep(1500, 250)
            winsound.Beep(1000, 150)
    except Exception:
        pass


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


def build_index(grid):
    """查找表：时间段 -> timeId、场地名 -> space。

    timeId 每天不同（场地 id 稳定），所以必须用目标日期当天的数据解析。
    """
    times = {}
    for slot in grid.get("spaceTimeInfo") or []:
        span = (norm_hm(slot.get("beginTime")), norm_hm(slot.get("endTime")))
        times[span] = str(slot.get("id"))
    spaces = {}
    for space in iter_spaces(grid):
        spaces[norm_space(space.get("spaceName"))] = space
    return times, spaces


def resolve_cell(times, spaces, spec):
    """返回 (time_id, space, cell)；数据里没有该时间段/场地时返回 None。"""
    time_id = times.get((spec["begin"], spec["end"]))
    space = spaces.get(spec["want"])
    if time_id is None or space is None:
        return None
    return time_id, space, space.get(time_id) or space.get(str(time_id))


def parse_groups(targets):
    """把 TARGETS 解析为组列表；每组的项拼成同一订单提交。

    每组 1~2 个 (时间段, 场地名)，同一组内一个时间段只能出现一次。
    兼容旧格式：元素直接是 (时间段, 场地名) 时视为单项目标组。
    """
    groups = []
    for entry in targets:
        if isinstance(entry, (list, tuple)) and entry and not isinstance(entry[0], str):
            items = list(entry)
        else:
            items = [entry]
        if not 1 <= len(items) <= 2:
            raise SystemExit(f"每个目标组最多包含 2 个 (时间段, 场地名)：{entry}")
        specs = []
        spans = set()
        for item in items:
            try:
                time_str, space_name = item
            except (TypeError, ValueError):
                raise SystemExit(f"目标格式应为 (时间段, 场地名)：{item}")
            parts = [norm_hm(part) for part in str(time_str).split("-")]
            if len(parts) != 2:
                raise SystemExit(f"时间格式应为 HH:MM-HH:MM：{time_str}")
            if (parts[0], parts[1]) in spans:
                raise SystemExit(f"同一组内一个时间段只能选一片场地：{time_str}")
            spans.add((parts[0], parts[1]))
            specs.append(
                {
                    "begin": parts[0],
                    "end": parts[1],
                    "want": norm_space(space_name),
                    "label": f"{space_name} {parts[0]}-{parts[1]}",
                }
            )
        groups.append(specs)
    return groups


def validate_specs(groups, grid):
    """用参考日期的数据校验目标名称是否存在，给出友好报错。"""
    times, spaces = build_index(grid)
    for group in groups:
        for spec in group:
            if (spec["begin"], spec["end"]) not in times:
                available = sorted(f"{b}-{e}" for b, e in times)
                raise SystemExit(
                    f"找不到时间段 {spec['begin']}-{spec['end']}；可选：{available}"
                )
            if spec["want"] not in spaces:
                names = sorted(str(sp.get("spaceName")) for sp in iter_spaces(grid))
                raise SystemExit(f"找不到场地 {spec['want']}号；可选：{names}")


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

def _make_auto_solver(cfg):
    """按 config 组装自动识别函数，返回 (solve, 名称)；不可用时 solve 为 None。

    solve(image_bytes, words) -> (points 或 None, margin 或 None)
    """
    name = str(getattr(cfg, "AUTO_SOLVER", "ts") or "ts").lower()
    min_margin = float(getattr(cfg, "AUTO_MIN_MARGIN", 0.10))
    try:
        if name == "ts":
            from captcha_auto2 import solve_points, warmup

            warmup()  # 缺依赖/模型时立刻失败，直接回退人工

            def solve(image, words):
                try:
                    points, info = solve_points(image, words, min_margin=min_margin)
                    return points, info.get("margin")
                except Exception as exc:
                    log(f"自动识别异常：{exc}")
                    return None, None

            return solve, name
        if name == "ddddocr":
            from captcha_auto import auto_solve_click_word

            def solve(image, words):
                try:
                    return auto_solve_click_word(image, words), None
                except Exception:
                    return None, None

            return solve, name
        if name == "onnx":
            # 自训求解器（pku-venue-captcha：DBNet-lite 检测 + CNN 字编码匹配，纯 ONNX CPU）。
            # 低置信/失败时回退 ts，ts 也不可用或失败时返回 None，交给换图/转人工逻辑。
            import io as _io
            import os as _os

            import numpy as _np
            from PIL import Image as _Image

            # 求解器仓库 https://github.com/Guests114514/pku-venue-captcha：
            # 依次尝试环境变量 CAPTCHA_SOLVER_ROOT、config 同名键、
            # 本项目下 vendor/pku-venue-captcha、相邻目录 ../pku-venue-captcha
            cands = []
            env_root = _os.environ.get("CAPTCHA_SOLVER_ROOT") or str(
                getattr(cfg, "CAPTCHA_SOLVER_ROOT", "") or ""
            )
            if env_root:
                cands.append(Path(env_root))
            cands += [ROOT / "vendor" / "pku-venue-captcha", ROOT.parent / "pku-venue-captcha"]
            root = next((c for c in cands if (c / "src" / "solve.py").exists()), None)
            try:
                if root is None:
                    tried = "、".join(str(c) for c in cands)
                    raise RuntimeError(
                        f"未找到自训求解器（找过：{tried}），可 clone "
                        "https://github.com/Guests114514/pku-venue-captcha 到 vendor/pku-venue-captcha"
                    )
                sys.path.insert(0, str(root / "src"))
                from solve import Solver

                solver = Solver()
            except Exception as exc:
                log(f"onnx 求解器不可用（{exc}），整体回退 ts")
                from captcha_auto2 import solve_points as _ts_all, warmup as _ts_warm

                _ts_warm()

                def solve(image, words):
                    try:
                        points, info = _ts_all(image, words, min_margin=min_margin)
                        return points, info.get("margin")
                    except Exception as exc2:
                        log(f"自动识别异常：{exc2}")
                        return None, None

                return solve, "ts"
            onnx_min_sim = float(getattr(cfg, "AUTO_ONNX_MIN_SIM", 0.2))
            ts_fallback = None
            try:
                from captcha_auto2 import solve_points as _ts_solve, warmup as _ts_warmup

                _ts_warmup()
                ts_fallback = _ts_solve
            except Exception as exc:
                log(f"onnx 分支的 ts 回退不可用（{exc}），低置信时将直接换图/转人工")

            def solve(image, words):
                margin = None
                try:
                    img = _np.asarray(_Image.open(_io.BytesIO(image)).convert("RGB"))
                    res = solver.solve(img, words)
                    if res is not None:
                        margin = float(res["min_sim"])
                        if margin >= onnx_min_sim:
                            return [(round(x), round(y)) for x, y in res["clicks"]], margin
                        log(f"onnx 低置信（min_sim={margin:.2f} < {onnx_min_sim}），尝试 ts 回退")
                except Exception as exc:
                    log(f"onnx 识别异常：{exc}")
                if ts_fallback is not None:
                    try:
                        points, info = ts_fallback(image, words, min_margin=min_margin)
                        if points:
                            return points, info.get("margin")
                    except Exception as exc:
                        log(f"ts 回退异常：{exc}")
                return None, margin

            return solve, name
        log(f"未知的 AUTO_SOLVER={name}，将使用人工点击")
    except Exception as exc:
        log(f"自动识别不可用（{exc}），将使用人工点击")
    return None, name


def solve_captcha(client, client_uid, cfg):
    """获取验证码 -> 点击 -> 校验，返回 (captchaVerification, captchaToken)。

    USE_AUTO_SOLVER 开启时自动识别，失败自动换一张重试；
    连续 AUTO_FALLBACK_AFTER 次失败才回退到人工点击。
    """
    use_auto = bool(getattr(cfg, "USE_AUTO_SOLVER", False))
    auto, auto_name = _make_auto_solver(cfg) if use_auto else (None, "")
    if auto is not None:
        log(f"验证码自动识别已启用（{auto_name}）")
    fallback_after = max(1, int(getattr(cfg, "AUTO_FALLBACK_AFTER", 8)))
    retry_gap = float(getattr(cfg, "AUTO_RETRY_GAP", 2.0))
    fails = 0

    while True:
        try:
            data = client.captcha_get(client_uid) or {}
        except VenueError as exc:
            if exc.code == 250 or "超出限制" in (exc.message or ""):
                log("验证码获取被限流，等待 18 秒后重试…")
                time.sleep(18)
                continue
            raise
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
        if auto is not None:
            t0 = time.time()
            points, margin = auto(image, words)
            cost = (time.time() - t0) * 1000
            extra = f" margin={margin:.3f}" if margin is not None else ""
            log(f"自动识别{'完成' if points else '失败'}{extra}（{cost:.0f} ms）")

        if not points:
            if auto is not None and fails < fallback_after:
                fails += 1
                log(f"换一张验证码重试（连续失败 {fails}/{fallback_after}）")
                time.sleep(retry_gap)
                continue
            if auto is not None:
                log(f"自动识别连续失败 {fails} 次，转人工点击")
            from captcha_ui import CaptchaCancelled, pick_points_gui

            try:
                points = pick_points_gui(image, words)
            except CaptchaCancelled as exc:
                raise SystemExit(str(exc))
            fails = 0

        point_str = json.dumps(
            [{"x": x, "y": y} for x, y in points], separators=(",", ":")
        )
        check = client.captcha_check(aes_ecb_base64(point_str, secret), token) or {}
        if check.get("repCode") == "0000":
            verification = aes_ecb_base64(token + "---" + point_str, secret)
            return verification, token

        fails += 1
        log(f"人机验证未通过（repCode={check.get('repCode')}），换一张重试…")
        time.sleep(retry_gap)


# ---------- 下单 ----------

def build_submit_body(site_id, date_str, grid, targets, phone, cred):
    items = [{"spaceId": t["space_id"], "timeId": t["time_id"]} for t in targets]
    fees = [t["fee"] for t in targets]
    order_price = round(sum(fees), 2) if all(fee is not None for fee in fees) else None
    dates = grid.get("reservationDateList") or [date_str]
    body = {
        "reservationOrderJson": json.dumps(items, ensure_ascii=False, separators=(",", ":")),
        "reservationDate": date_str,
        "weekStartDate": dates[0],
        "reservationType": -1,  # RESERVATION_TYPE.COMMON（半场），前端默认值
        "totalAmt": None,
        "orderPrice": order_price,  # 组内各项单价之和（与前端一致）
        "orderPin": encrypt_order_pin(500, 400),
        "venueSiteId": site_id,
        "phone": phone,
    }
    if cred:
        body["captchaVerification"], body["captchaToken"] = cred
    return body


def fetch_reference_grid(client, site_id, date_str):
    """目标日期未开放时，用今天的数据校验目标（轮询时会按当天实时数据重新解析）。"""
    try:
        return client.day_info(site_id, date_str)
    except VenueError as exc:
        if exc.code in (408, 406, 401):
            raise
        log(f"目标日期尚未开放（{exc.message or exc.code}），改用今天的场次数据校验目标")
        return client.day_info(site_id, date.today().isoformat())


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

    grid = fetch_reference_grid(client, site_id, date_str)
    groups = parse_groups(cfg.TARGETS)
    validate_specs(groups, grid)
    all_specs = [spec for group in groups for spec in group]
    phone = pick_phone(grid, cfg)
    captcha_required = need_captcha(grid, cfg)
    for g_index, group in enumerate(groups):
        log(f"目标组 {g_index + 1}：" + " + ".join(spec["label"] for spec in group))
    if phone:
        log(f"预约手机号：{phone[:3]}****{phone[-4:]}")
    log(f"人机验证：{'需要' if captcha_required else '不需要'}")

    # 目标日期已开放且所有目标都不可约时，直接退出（省掉一次验证码）
    if date_str in (grid.get("reservationDateList") or []):
        times, spaces = build_index(grid)
        found = [resolve_cell(times, spaces, spec) for spec in all_specs]
        # 只有所有目标都有格子数据且均不可约时才提前退出；格子缺失视为数据未就绪
        if found and all(item and item[2] and not is_free(item[2]) for item in found):
            log("目标日期当前已无可用场次（均已被预约或不可预约），脚本退出")
            print("提示：请修改 config.py 中的 TARGETS 后重新运行。", flush=True)
            beep(2)
            return 3

    creds = []
    if captcha_required:
        count = max(1, int(getattr(cfg, "PRE_SOLVE_COUNT", 1)))
        for index in range(count):
            log(f"准备人机验证（{index + 1}/{count}）")
            verification, token = solve_captcha(client, client_uid, cfg)
            creds.append((verification, token, time.time()))
        log("人机验证已就绪，等待开抢…")

    wait_until(start_ts + float(getattr(cfg, "SUBMIT_DELAY", 0.3)))

    poll_interval = float(getattr(cfg, "POLL_INTERVAL", 0.5))
    request_gap = float(getattr(cfg, "REQUEST_GAP", 2.0))
    max_attempts = max(1, int(getattr(cfg, "MAX_ATTEMPTS_PER_TARGET", 2)))
    # 迟到启动（开抢时间已过）时也至少保留完整的尝试窗口
    deadline = max(start_ts, time.time()) + float(getattr(cfg, "HARD_DEADLINE_MINUTES", 10)) * 60
    grace_until = start_ts + float(getattr(cfg, "SOLD_OUT_GRACE_SECONDS", 90))

    base_of_group = []
    cursor = 0
    for group in groups:
        base_of_group.append(cursor)
        cursor += len(group)

    attempts = [0] * len(all_specs)
    done = [False] * len(groups)
    successes = []
    sold_out = False
    sold_out_rounds = 0
    last_status = {}
    booked = False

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
        times, spaces = build_index(grid)
        unknown = False
        status_seen = {}
        cells = {}
        for flat, spec in enumerate(all_specs):
            if attempts[flat] >= max_attempts:
                continue
            found = resolve_cell(times, spaces, spec)
            if found is None or found[2] is None:
                unknown = True  # 该日数据暂缺这个场次/格子，先不判定
                status_seen[flat] = None
            else:
                status_seen[flat] = (found[2] or {}).get("reservationStatus")
                if is_free(found[2]):
                    cells[flat] = found

        # 状态变化时打日志，便于区分“被抢光”和“数据未放出来”
        for flat, status in status_seen.items():
            if last_status.get(flat, "?") == status:
                continue
            last_status[flat] = status
            spec = all_specs[flat]
            if status is None:
                log(f"{spec['label']}：该日数据暂缺此场次，继续轮询")
            elif status != 1:
                log(f"{spec['label']}：当前不可约（reservationStatus={status}）")

        for g_index, group in enumerate(groups):
            if done[g_index]:
                continue
            avail = []
            for item_no, spec in enumerate(group):
                flat = base_of_group[g_index] + item_no
                found = cells.get(flat)
                if not found:
                    continue
                time_id, space, cell = found
                avail.append(
                    {
                        "space_id": str(space.get("id")),
                        "time_id": time_id,
                        "space_name": space.get("spaceName"),
                        "fee": to_number(cell.get("orderFee")),
                        "begin": spec["begin"],
                        "end": spec["end"],
                        "flat": flat,
                        "label": spec["label"],
                    }
                )
            if not avail:
                continue

            label = " + ".join(item["label"] for item in avail)
            # 验证码类失败（预解凭据被新验证码顶掉/过期等）立即换一张、重试同一组
            while time.time() < deadline:
                if creds:
                    verification, token, checked_at = creds.pop(0)
                    cred = (verification, token)
                elif captcha_required:
                    log("获取新的验证码…")
                    cred = solve_captcha(client, client_uid, cfg)
                    checked_at = time.time()
                else:
                    cred = None
                    checked_at = 0.0

                # 实测校验通过后立刻提交订单会被判“验证码非法校验”，需稳定几秒再用
                settle = float(getattr(cfg, "CAPTCHA_SETTLE_SECONDS", 3.0))
                if cred is not None and settle > 0:
                    remain = checked_at + settle - time.time()
                    if remain > 0:
                        time.sleep(remain)

                log(f"第 {g_index + 1} 组尝试 {label}（一单 {len(avail)} 片）")
                try:
                    resp = client.order_submit(
                        build_submit_body(site_id, date_str, grid, avail, phone, cred)
                    )
                except VenueError as exc:
                    if exc.code in (408, 406, 401):
                        log("登录状态失效，请更新 config.py 里的 ACCESS_TOKEN")
                        return 2
                    message = exc.message or ""
                    log(f"未成功：{message or exc.code}")
                    if "未支付的订单" in message:
                        log("存在未支付的订单，服务器拒绝新订单；请先在网页处理该订单后重试")
                        beep(2)
                        return 2
                    if "每天只能预约" in message:
                        log("今日预约次数已达上限，脚本退出")
                        beep(2)
                        return 2
                    if "验证码" in message and captcha_required:
                        # 验证码类失败不消耗尝试次数：有备用凭据就直接换用提交；
                        # 没有备用时下一轮现解（含取图与稳定等待），不额外空等
                        continue
                    for item in avail:
                        attempts[item["flat"]] += 1
                    time.sleep(request_gap)
                    break

                if resp and resp.get("tradeNo"):
                    order_id = resp.get("id") or resp.get("orderId") or ""
                    url = f"https://epe.pku.edu.cn/venue/venue-reservation/{order_id}?tradeNo={resp['tradeNo']}"
                    done[g_index] = True
                    successes.append((g_index + 1, label, url))
                    print()
                    print("=" * 64)
                    print(f"第 {g_index + 1} 组抢场成功！订单已提交，请打开以下链接完成支付：")
                    print(url)
                    print("=" * 64)
                    print()
                    booked = True
                    break

                log(f"响应异常（无 tradeNo）：{resp}")
                for item in avail:
                    attempts[item["flat"]] += 1
                time.sleep(request_gap)
                break

            if booked:
                break  # 已成功，不再尝试后面的组

        if booked:
            break

        if not unknown and not cells:
            if time.time() >= grace_until:
                sold_out_rounds += 1
                if sold_out_rounds >= 2:
                    sold_out = True
                    break
            # 宽限期内不判“已抢光”，继续轮询等服务器数据/状态就绪
        else:
            sold_out_rounds = 0

        time.sleep(poll_interval)

    if successes:
        if len(groups) > 1:
            log(f"第 {successes[0][0]} 组已成功，其余组不再尝试（存在未支付订单时服务器不允许新订单）")
        print("订单链接：")
        for g_no, label, url in successes:
            print(f"  第 {g_no} 组（{label}）：{url}")
        log("脚本到此结束，不处理支付")
        beep()
        return 0

    if sold_out:
        log("所有目标组都已无可用场次或已无法再尝试，脚本退出")
        print("提示：请修改 config.py 中的 TARGETS 后重新运行。", flush=True)
        beep(2)
        return 3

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
    except VenueError as exc:
        log(f"接口请求失败：{exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
