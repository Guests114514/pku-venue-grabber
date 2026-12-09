# -*- coding: utf-8 -*-
"""可选：基于 Text_select_captcha v8（纯 ONNX）的点选验证码自动识别（实验性，默认关闭）。

依赖：Text_select_captcha 项目（依次尝试环境变量 TS_CAPTCHA_ROOT、
本项目下 vendor/Text_select_captcha、相邻目录 ../Text_select_captcha），
并 pip install -r 它的 requirements.txt。

思路：本站点的提示字是接口单独返回的、不在图里。因此不走它的完整流水线，
而是：YOLO 只检测图上的场景字 -> 把提示字渲染成"白底黑字"小图（v8 提示字
的训练形态）-> 共用 v8 encoder 编码 -> N×M 余弦相似度 + 全局最优一一分配
-> 按提示字顺序输出点击坐标。不做字符分类，失败时返回 None。
"""
import io
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = (
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
)

_pipe = None


def _ts_root():
    env = os.environ.get("TS_CAPTCHA_ROOT")
    if env:
        return Path(env)
    here = Path(__file__).resolve().parent
    for cand in (here / "vendor" / "Text_select_captcha", here.parent / "Text_select_captcha"):
        if (cand / "src").exists():
            return cand
    return here / "vendor" / "Text_select_captcha"


def _load_pipeline():
    global _pipe
    if _pipe is None:
        root = _ts_root()
        if not (root / "src").exists():
            raise FileNotFoundError(
                f"找不到 Text_select_captcha 项目：{root}"
                "（可 clone 到 vendor/ 或用 TS_CAPTCHA_ROOT 指定）"
            )
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from src import V8Pipeline

        _pipe = V8Pipeline()
    return _pipe


def warmup():
    """提前加载模型；不可用时尽早抛错（供主流程决定是否回退人工）。"""
    _load_pipeline()


def _font(size):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise FileNotFoundError("找不到可用的中文字体（尝试了 simhei/msyhbd/msyh）")


def render_char_crop(ch, px=64, margin=3):
    """把一个提示字渲染成白底黑字、贴边紧裁的 RGB 小图（v8 提示字的训练形态）。"""
    font = _font(px)
    bx = ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), ch, font=font)
    w, h = bx[2] - bx[0], bx[3] - bx[1]
    img = Image.new("RGB", (w + 2 * margin, h + 2 * margin), (255, 255, 255))
    ImageDraw.Draw(img).text(
        (margin - bx[0], margin - bx[1]), ch, font=font, fill=(0, 0, 0)
    )
    return np.asarray(img)


def solve_with_plan(pipe, image, words, min_margin=0.10):
    """核心流程，返回 (点击点列表 或 None, 调试信息 dict)。"""
    from src import exact_assignment
    from src.imageio import load_rgb

    rgb = load_rgb(np.asarray(image.convert("RGB")))
    dets = pipe.detector.detect(rgb)
    # 检测框去重：中心几乎重合的重复框只保留得分高的那个
    targets = []
    for det in sorted(
        (d for d in dets if d.cls == pipe.target_cls), key=lambda d: -d.score
    ):
        cx, cy = (det.box[0] + det.box[2]) / 2.0, (det.box[1] + det.box[3]) / 2.0
        if any(
            abs(cx - (t.box[0] + t.box[2]) / 2.0) < 6
            and abs(cy - (t.box[1] + t.box[3]) / 2.0) < 6
            for t in targets
        ):
            continue
        targets.append(det)
    info = {
        "n_dets": len(dets),
        "n_targets": len(targets),
        "target_boxes": [d.box for d in targets],
    }
    if len(targets) < len(words):
        info["why"] = f"场景字不足: {len(targets)} < {len(words)}"
        return None, info

    target_tensors = pipe.encoder.tensors_from_rgbs(
        [pipe._crop(rgb, d.box, pipe.crop_pad) for d in targets], pipe.prep
    )
    hint_tensors = pipe.encoder.tensors_from_rgbs(
        [render_char_crop(ch) for ch in words], pipe.prep
    )
    hint_emb = pipe.encoder.embed_tensors(hint_tensors)
    target_emb = pipe.encoder.embed_tensors(target_tensors)
    sim = hint_emb @ target_emb.T
    perm, score, margin = exact_assignment(sim)
    info.update(sim=sim, perm=perm, margin=float(margin))

    if margin < min_margin:
        info["why"] = f"低置信: margin={margin:.3f}"
        return None, info

    points, boxes = [], []
    for i, j in enumerate(perm):
        if j < 0:
            info["why"] = "存在未匹配的提示字"
            return None, info
        x1, y1, x2, y2 = targets[j].box
        points.append(((x1 + x2) / 2.0, (y1 + y2) / 2.0))
        boxes.append((x1, y1, x2, y2))

    # 两个提示字落到近同一点时服务端必然判失败（重复点击），直接放弃
    for a in range(len(points)):
        for b in range(a + 1, len(points)):
            if (
                abs(points[a][0] - points[b][0])
                + abs(points[a][1] - points[b][1])
                < 8
            ):
                info["why"] = "存在过近/重复的点击点"
                return None, info

    info["boxes"] = boxes
    return points, info


def solve_points(image_bytes, words, min_margin=0.10):
    """返回 (310x155 坐标系的点击点列表 或 None, 调试信息 dict)。"""
    pipe = _load_pipeline()
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = image.size
    points, info = solve_with_plan(pipe, image, words, min_margin)
    if not points:
        return None, info
    return [(round(310 * cx / w), round(155 * cy / h)) for cx, cy in points], info


def auto_solve_click_word(image_bytes, words, min_margin=0.10):
    """返回 310x155 坐标系的 [(x, y), ...]（按提示字顺序）；识别不可靠时返回 None。"""
    try:
        points, _ = solve_points(image_bytes, words, min_margin)
        return points
    except Exception:
        return None
