# -*- coding: utf-8 -*-
"""智慧场馆(chingo)接口客户端：请求签名、登录态与核心 API。

本文件只依赖 requests + pycryptodome，不含任何个人信息。
"""
import base64
import hashlib
import time

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

BASE_URL = "https://epe.pku.edu.cn/venue-server"
APP_KEY = "8fceb735082b5a529312040b58ea780b"
SIGN_SECRET = "c640ca392cd45fb3a55b00a63a86c618"

# orderPin 脱敏参数（前端反混淆所得，与 cgAuthorization 登录态无关）
_ORDER_PIN_KEY = b"c1h2i5n6g2o2k4a7"
_ORDER_PIN_IV = b"C2H3I4N5G2O3K1E4"

# 前端签名时排除的字段
_SIGN_EXCLUDE = {"gmtCreate", "gmtModified", "creator", "modifier", "id", "_index", "_rowKey"}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0"
)


class VenueError(Exception):
    def __init__(self, code, message, payload=None):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message or ""
        self.payload = payload


def _js_str(value):
    """按 JS 的 + 拼接语义把值转成字符串（布尔/整数值浮点数与 Python 不同）。"""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def calc_sign(timestamp, path, data):
    """复刻前端 G()：MD5(secret + path + 排序后的 k+v + timestamp + ' ' + secret)。"""
    raw = SIGN_SECRET + path
    if isinstance(data, dict):
        for key in sorted(data):
            value = data[key]
            if key in _SIGN_EXCLUDE:
                continue
            if isinstance(value, (dict, list)) or value is None or value == "":
                continue
            raw += key + _js_str(value)
    raw += str(timestamp) + " " + SIGN_SECRET
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def aes_ecb_base64(plaintext, key):
    """验证码协议用：AES-ECB / Pkcs7，输出 Base64（对应前端加密函数 d()）。"""
    cipher = AES.new(key.encode("utf-8"), AES.MODE_ECB)
    return base64.b64encode(cipher.encrypt(pad(plaintext.encode("utf-8"), 16))).decode("ascii")


def encrypt_order_pin(client_x, client_y):
    """下单 orderPin：AES-CBC / Pkcs7，输出 hex（对应前端 keySetPassword()）。"""
    cipher = AES.new(_ORDER_PIN_KEY, AES.MODE_CBC, _ORDER_PIN_IV)
    return cipher.encrypt(pad(f"{client_x},{client_y}".encode("utf-8"), 16)).hex()


class VenueClient:
    def __init__(self, token="", timeout=8.0):
        self.token = (token or "").strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Origin": "https://epe.pku.edu.cn",
                "Referer": "https://epe.pku.edu.cn/venue/",
            }
        )

    def _send(self, method, path, data):
        data = {
            k: (v.strip() if isinstance(v, str) else v)
            for k, v in (data or {}).items()
            if k not in _SIGN_EXCLUDE
        }
        ts = int(time.time() * 1000)
        headers = {"app-key": APP_KEY, "timestamp": str(ts)}
        url = BASE_URL + path
        try:
            if method == "GET":
                query = dict(data)
                query["nocache"] = ts  # GET 的 nocache 也参与签名
                headers["sign"] = calc_sign(ts, path, query)
                if self.token:
                    headers["cgAuthorization"] = self.token
                resp = self.session.get(url, params=query, headers=headers, timeout=self.timeout)
            else:
                # 前端 POST 为表单编码（application/x-www-form-urlencoded），
                # null/undefined 字段直接省略，服务端按表单参数验签
                form = {
                    k: _js_str(v) if isinstance(v, (bool, float)) else v
                    for k, v in data.items()
                    if v is not None
                }
                headers["sign"] = calc_sign(ts, path, form)
                if self.token:
                    headers["cgAuthorization"] = self.token
                resp = self.session.post(url, data=form, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise VenueError(-1, f"网络错误: {exc}")

        try:
            body = resp.json()
        except ValueError:
            raise VenueError(resp.status_code, f"非 JSON 响应: {resp.text[:120]}")

        code = body.get("code") if isinstance(body, dict) else None
        if code == 200:
            return body.get("data")
        if isinstance(body, dict) and code is None and "repCode" in body:
            return body  # 验证码协议体直接返回
        message = ""
        if isinstance(body, dict):
            message = body.get("message") or body.get("msg") or ""
        raise VenueError(code if code is not None else resp.status_code, message, body)

    def get(self, path, params=None):
        return self._send("GET", path, params)

    def post(self, path, data):
        return self._send("POST", path, data)

    # ---------- 场地预约 ----------

    def day_info(self, site_id, search_date):
        # hasReserveInfo=1 带上才会返回 orderParamView（手机号、验证码开关等）
        return self.get(
            "/api/reservation/day/info",
            {"venueSiteId": site_id, "searchDate": search_date, "hasReserveInfo": 1},
        )

    # ---------- 行为验证码 ----------

    def captcha_get(self, client_uid):
        return self.get(
            "/api/captcha/get",
            {
                "captchaType": "clickWord",
                "clientUid": client_uid,
                "ts": int(time.time() * 1000),
            },
        )

    def captcha_check(self, point_json_b64, token):
        return self.post(
            "/api/captcha/check",
            {"captchaType": "clickWord", "pointJson": point_json_b64, "token": token},
        )

    # ---------- 下单 ----------

    def order_submit(self, body):
        return self.post("/api/reservation/order/submit", body)
