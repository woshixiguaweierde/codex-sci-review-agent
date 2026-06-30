"""
EZProxy Cookie authentication helper for authorized institutional access.

工作方式：
  1. 启动时检查本地 cookie cache 是否有效
  2. 若无效 → 打开浏览器让用户手动登录机构 EZProxy
  3. 登录后，将 Cookie 保存到缓存文件
  4. 下载器每次请求携带这些 Cookie，通过 EZProxy 访问订阅期刊

用法:
  from data.ezproxy_auth import EZProxyAuth
  auth = EZProxyAuth(
      proxy_url="https://login.proxy.example.edu/",
      cookie_file=Path("data/cache/ezproxy_cookies.json"),
  )
  cookies = auth.get_cookies()  # 返回 dict，自动续期
"""

import json, sys, time, webbrowser, http.cookiejar
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


class EZProxyAuth:
    """EZProxy Cookie 认证管理。"""

    def __init__(
        self,
        proxy_url: str = "https://login.proxy.example.edu/",
        cookie_file: Optional[Path] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
    ):
        self.proxy_url = proxy_url.rstrip("/")
        self.cookie_file = cookie_file or (PROJECT_ROOT / "data" / "cache" / "ezproxy_cookies.json")
        self.cookie_file.parent.mkdir(parents=True, exist_ok=True)
        self.username = username
        self.password = password

    def get_cookies(self) -> dict:
        """获取有效的 Cookie dict。优先从缓存读取，过期则重新登录。"""
        cached = self._load_cached_cookies()
        if cached and self._is_valid(cached):
            return cached

        # Cookie 过期或不存在 → 需要重新认证
        return self._authenticate()

    def _authenticate(self) -> dict:
        """通过 EZProxy 认证获取新 Cookie。"""
        print(f"\n  EZProxy 认证")
        print(f"     代理地址: {self.proxy_url}")

        if self.username and self.password:
            # 自动登录
            return self._auto_login()
        else:
            # 手动登录
            return self._manual_login()

    def _auto_login(self) -> dict:
        """使用用户名密码自动登录 EZProxy。"""
        session = httpx.Client(follow_redirects=True, timeout=30)

        # Step 1: 访问代理首页，获取初始 Cookie 和登录表单
        resp = session.get(self.proxy_url)
        if resp.status_code != 200:
            raise RuntimeError(f"EZProxy 无法访问: HTTP {resp.status_code}")

        # Step 2: EZProxy 通常是 CAS / 统一认证 → 表单 POST
        # 尝试解析 login form（CAS 标准格式）
        import re
        lt_match = re.search(r'name="lt"\s+value="([^"]+)"', resp.text)
        execution_match = re.search(r'name="execution"\s+value="([^"]+)"', resp.text)

        if lt_match:
            # CAS 认证
            login_data = {
                "username": self.username,
                "password": self.password,
                "lt": lt_match.group(1),
                "execution": execution_match.group(1) if execution_match else "e1s1",
                "_eventId": "submit",
                "submit": "登录",
            }
            login_url = self.proxy_url + "/login"
            # 实际 CAS URL 可能在重定向页面上
            form_action = re.search(r'action="([^"]+)"', resp.text)
            if form_action:
                login_url = form_action.group(1)
                if login_url.startswith("/"):
                    login_url = self.proxy_url.rstrip("/") + login_url

            resp2 = session.post(login_url, data=login_data)
        else:
            # 尝试直接 POST 到 /login
            login_data = {
                "username": self.username,
                "password": self.password,
                "submit": "登录",
            }
            resp2 = session.post(f"{self.proxy_url}/login", data=login_data)

        if "登录失败" in resp2.text or "用户名或密码" in resp2.text or "Invalid" in resp2.text:
            raise RuntimeError("EZProxy 登录失败 — 请检查机构账号或认证页面")

        # 提取 Cookie
        cookies = dict(session.cookies)
        if not cookies:
            raise RuntimeError("EZProxy 登录后未获取到有效 Cookie")

        self._save_cookies(cookies)
        print(f"     自动登录成功，Cookie 已缓存")
        return cookies

    def _manual_login(self) -> dict:
        """打开浏览器让用户手动登录，然后粘贴 Cookie。"""
        print(f"\n     请打开浏览器访问: {self.proxy_url}")
        print(f"     使用本人机构账号完成统一身份认证")
        print()
        webbrowser.open(self.proxy_url)

        print(f"     登录成功后，请按以下步骤获取 Cookie：")
        print(f"     1. 按 F12 打开开发者工具")
        print(f"     2. 切换到 Application (或 存储) 标签")
        print(f"     3. 左侧选择 Cookies → {urlparse(self.proxy_url).hostname}")
        print(f"     4. 复制所有 Cookie 内容，粘贴到这里")
        print(f"     5. 输入空行结束")
        print()

        lines = []
        print("     粘贴 Cookie (格式: Name=Value, 一行一个，空行结束):")
        while True:
            line = sys.stdin.readline().strip()
            if not line:
                break
            if "=" in line:
                parts = line.split("=", 1)
                lines.append((parts[0].strip(), parts[1].strip()))

        if lines:
            cookies = dict(lines)
            self._save_cookies(cookies)
            print(f"     Cookie 已保存 ({len(cookies)} 个)")
            return cookies

        raise RuntimeError("未提供 Cookie — 无法使用代理渠道")

    def _load_cached_cookies(self) -> Optional[dict]:
        if not self.cookie_file.exists():
            return None
        try:
            data = json.loads(self.cookie_file.read_text(encoding="utf-8"))
            return data.get("cookies", {})
        except Exception:
            return None

    def _save_cookies(self, cookies: dict):
        self.cookie_file.write_text(json.dumps({
            "cookies": cookies,
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "proxy_url": self.proxy_url,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    def _is_valid(self, cookies: dict) -> bool:
        """快速校验 Cookie 是否可能仍然有效。"""
        # 简单检查：尝试访问代理首页，看是否重定向到登录页
        try:
            resp = httpx.get(self.proxy_url, cookies=cookies, timeout=10, follow_redirects=True)
            return "登录" not in resp.text[:2000] and resp.status_code == 200
        except Exception:
            return False

    @property
    def is_authenticated(self) -> bool:
        cached = self._load_cached_cookies()
        return cached is not None and self._is_valid(cached)


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="EZProxy Auth for authorized institutional access")
    parser.add_argument("--login", action="store_true", help="手动重新登录")
    parser.add_argument("--check", action="store_true", help="检查 Cookie 是否有效")
    parser.add_argument("--username", default=None)
    parser.add_argument("--password", default=None)
    args = parser.parse_args()

    auth = EZProxyAuth(username=args.username, password=args.password)

    if args.check:
        if auth.is_authenticated:
            print("Cookie 有效，可以继续使用")
        else:
            print("Cookie 过期或不存在 — 需要重新登录")
    else:
        cookies = auth.get_cookies()
        print(f"获取到 {len(cookies)} 个 Cookie")
        for name in sorted(cookies.keys()):
            print(f"  {name}={cookies[name][:20]}...")
