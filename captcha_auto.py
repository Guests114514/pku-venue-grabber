# -*- coding: utf-8 -*-
"""可选：点选文字验证码的自动识别（实验性，默认关闭）。

依赖：pip install ddddocr pillow
思路：ddddocr 检测模型找出所有字符框 -> OCR 识别每个字符 -> 按 wordList 顺序匹配。
准确率取决于验证码样式，识别失败会自动回退到人工点击。
"""
import io

_detector = None
_ocr = None


def auto_solve_click_word(image_bytes, words):
    """返回 310x155 坐标系的 [(x, y), ...]；识别不可靠时返回 None。"""
    global _detector, _ocr
    try:
        import ddddocr
        from PIL import Image
    except ImportError:
        return None

    try:
        if _detector is None:
            _detector = ddddocr.DdddOcr(det=True, show_ad=False)
        if _ocr is None:
            _ocr = ddddocr.DdddOcr(ocr=True, show_ad=False)

        boxes = _detector.detection(image_bytes)
        if not boxes:
            return None

        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        width, height = image.size

        candidates = []
        for box in boxes:
            x1, y1, x2, y2 = [int(v) for v in box[:4]]
            crop = image.crop((max(0, x1), max(0, y1), min(width, x2), min(height, y2)))
            buf = io.BytesIO()
            crop.save(buf, format="PNG")
            char = _ocr.classification(buf.getvalue())
            candidates.append((char, (x1 + x2) // 2, (y1 + y2) // 2))

        used = set()
        points = []
        for word in words:
            hit = None
            for index, (char, _, _) in enumerate(candidates):
                if index in used:
                    continue
                if char == word or (char and (word in char or char in word)):
                    hit = index
                    break
            if hit is None:
                return None
            used.add(hit)
            _, cx, cy = candidates[hit]
            points.append((round(310 * cx / width), round(155 * cy / height)))
        return points
    except Exception:
        return None
