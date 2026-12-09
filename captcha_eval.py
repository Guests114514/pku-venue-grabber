# -*- coding: utf-8 -*-
"""验证码识别率实测：抓真实样本 -> 自动识别 -> 服务端 check 验证。

用法：python captcha_eval.py [样本数, 默认30] [间隔秒, 默认8] [求解器: ddddocr|ts, 默认 ddddocr]
输出：识别出坐标的比例、端到端通过率（Wilson 95% 置信区间）。

注意：服务端对验证码发放有限流（[250]，约连发 8 张后冷却），
间隔建议 >= 10 秒；被限流的样本会单独统计、不计入有效样本。
"""
import base64
import json
import math
import sys
import time
from pathlib import Path

import config
from venue_api import VenueClient, VenueError, aes_ecb_base64

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "captcha_eval"
BLOCKED_MARKS = ("250", "超出限制")


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    center = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, center - half), min(1.0, center + half)


def load_solver(name):
    if name == "ts":
        from captcha_auto2 import solve_points

        def solve(image, words):
            points, info = solve_points(image, words, min_margin=-1)
            margin = info.get("margin")
            return points, margin

        print("求解器: Text_select_captcha v8（字形匹配）")
        return solve

    from captcha_auto import auto_solve_click_word

    def solve(image, words):
        return auto_solve_click_word(image, words), None

    print("求解器: ddddocr")
    return solve


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    gap = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0
    solver_name = sys.argv[3] if len(sys.argv) > 3 else "ddddocr"
    solve = load_solver(solver_name)

    client = VenueClient(config.ACCESS_TOKEN)
    uid = "point-eval-" + str(int(time.time()))
    OUT.mkdir(exist_ok=True)

    fetched = produced = passed = blocked = failed_fetch = 0
    for i in range(count):
        try:
            data = client.captcha_get(uid) or {}
        except VenueError as exc:
            if any(mark in str(exc.code) or mark in (exc.message or "") for mark in BLOCKED_MARKS):
                blocked += 1
                print(f"[{i + 1}/{count}] 被限流（{exc}），等待冷却…")
                time.sleep(20)
            else:
                failed_fetch += 1
                print(f"[{i + 1}/{count}] 获取失败：{exc}")
                time.sleep(gap)
            continue

        rep = data.get("repData") or {}
        words = rep.get("wordList") or []
        image = base64.b64decode(rep.get("originalImageBase64") or "")
        token, secret = rep.get("token"), rep.get("secretKey")
        if data.get("repCode") != "0000" or not (token and secret and image):
            blocked += 1
            print(f"[{i + 1}/{count}] 获取失败 repCode={data.get('repCode')}")
            time.sleep(gap)
            continue
        fetched += 1

        stamp = time.strftime("%H%M%S")
        (OUT / f"{stamp}_{i:03d}.png").write_bytes(image)
        (OUT / f"{stamp}_{i:03d}.json").write_text(
            json.dumps(words, ensure_ascii=False), encoding="utf-8"
        )

        t0 = time.time()
        points, margin = solve(image, words)
        cost = (time.time() - t0) * 1000
        tail = f" margin={margin:.3f}" if margin is not None else ""
        if not points:
            print(f"[{i + 1}/{count}] {words} -> 未识别出完整坐标{tail} {cost:.0f}ms")
            time.sleep(gap)
            continue
        produced += 1

        point_str = json.dumps(
            [{"x": x, "y": y} for x, y in points], separators=(",", ":")
        )
        check = client.captcha_check(aes_ecb_base64(point_str, secret), token) or {}
        ok = check.get("repCode") == "0000"
        passed += ok
        detail = "通过" if ok else f"未通过 {check.get('repCode')}"
        print(f"[{i + 1}/{count}] {words} {points} -> {detail}{tail} {cost:.0f}ms")
        time.sleep(gap)

    print()
    print(f"采样: {count}  有效样本: {fetched}  限流: {blocked}  其他失败: {failed_fetch}")
    lo1, hi1 = wilson(produced, fetched)
    lo2, hi2 = wilson(passed, fetched)
    print(
        f"识别出坐标: {produced}/{fetched} = {produced / fetched:.1%} (95% CI {lo1:.1%}~{hi1:.1%})"
        if fetched
        else "识别出坐标: 无有效样本"
    )
    print(
        f"端到端通过: {passed}/{fetched} = {passed / fetched:.1%} (95% CI {lo2:.1%}~{hi2:.1%})"
        if fetched
        else "端到端通过: 无有效样本"
    )
    print(f"样本已保存到 {OUT}")


if __name__ == "__main__":
    main()
