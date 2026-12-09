# -*- coding: utf-8 -*-
"""点选文字验证码的点击界面（tkinter）。

图片按原始尺寸显示，坐标按比例换算到服务端要求的 310x155 画布。
"""
import base64
import tkinter as tk


class CaptchaCancelled(Exception):
    pass


def _enable_dpi_awareness():
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def pick_points_gui(image_bytes, words):
    """弹出窗口让用户按顺序点击，返回 310x155 坐标系下的 [(x, y), ...]。"""
    _enable_dpi_awareness()
    root = tk.Tk()
    root.title("人机验证")
    root.attributes("-topmost", True)

    photo = tk.PhotoImage(data=base64.b64encode(image_bytes).decode("ascii"))
    width, height = photo.width(), photo.height()

    tk.Label(
        root,
        text="请依次点击：" + " → ".join(words),
        font=("Microsoft YaHei", 14),
        fg="#b30000",
    ).pack(pady=6)

    canvas = tk.Canvas(root, width=width, height=height, highlightthickness=0, cursor="crosshair")
    canvas.pack()
    canvas.create_image(0, 0, anchor="nw", image=photo)

    points = []
    state = {"cancelled": False}

    def on_close():
        state["cancelled"] = True
        root.destroy()

    def on_click(event):
        if len(points) >= len(words):
            return
        points.append((event.x, event.y))
        r = 12
        canvas.create_oval(
            event.x - r, event.y - r, event.x + r, event.y + r, outline="red", width=2
        )
        canvas.create_text(
            event.x, event.y, text=str(len(points)), fill="red", font=("Arial", 12, "bold")
        )
        if len(points) == len(words):
            root.after(250, root.destroy)

    root.protocol("WM_DELETE_WINDOW", on_close)
    canvas.bind("<Button-1>", on_click)
    root.mainloop()

    if len(points) != len(words):
        raise CaptchaCancelled("验证码窗口被关闭或点击不完整")

    return [(round(310 * x / width), round(155 * y / height)) for x, y in points]
