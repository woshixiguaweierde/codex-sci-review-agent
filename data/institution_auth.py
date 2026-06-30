"""
Authorized institutional cookie management.

This module is intentionally generic. Copy an example institution entry into an
ignored local config before using real library endpoints or cookies.
"""

from __future__ import annotations

import json
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class MultiInstitutionAuth:
    """Manage cookie files for authorized institutional access."""

    INSTITUTIONS = {
        "example_ezproxy": {
            "name": "Example EZProxy Library",
            "cookie_file": "data/cache/example_ezproxy_cookies.json",
            "proxy_url": "https://login.proxy.example.edu/",
            "type": "ezproxy",
            "test_url": "https://login.proxy.example.edu/",
        },
        "example_publisher": {
            "name": "Example Publisher Session",
            "cookie_file": "data/cache/example_publisher_cookies.json",
            "proxy_url": None,
            "type": "federated_login",
            "test_url": "https://publisher.example.com/",
            "target_cookies": [".publisher.example.com"],
        },
    }

    def __init__(self):
        self._cookies_cache: dict[str, dict] = {}

    def get_cookies(self, institution_id: str) -> Optional[dict]:
        """Return a valid cookie dict for one institution, or None."""
        if institution_id in self._cookies_cache:
            return self._cookies_cache[institution_id]

        info = self.INSTITUTIONS.get(institution_id)
        if not info:
            return None

        cached = self._load_cookies(info["cookie_file"])
        if cached and self._is_valid(cached, info.get("test_url")):
            self._cookies_cache[institution_id] = cached
            return cached

        return None

    def get_all_valid_cookies(self) -> dict[str, dict]:
        """Return all authenticated institution cookie dicts."""
        result = {}
        for inst_id in self.INSTITUTIONS:
            cookies = self.get_cookies(inst_id)
            if cookies:
                result[inst_id] = cookies
        return result

    def manual_login(self, institution_id: str) -> dict:
        """Prompt the user to log in through a browser and paste cookies."""
        info = self.INSTITUTIONS.get(institution_id)
        if not info:
            raise ValueError(f"Unknown institution: {institution_id}")

        print(f"\n  Manual login required: {info['name']}")
        print("  Only use accounts and sessions you are authorized to use.")
        print()

        if info.get("type") == "ezproxy":
            return self._ezproxy_manual_login(info)
        return self._publisher_manual_login(info)

    def _ezproxy_manual_login(self, info: dict) -> dict:
        url = info.get("proxy_url") or info.get("test_url")
        print(f"     1. Open the library proxy: {url}")
        print("     2. Complete institutional login in the browser.")
        print("     3. Open developer tools, then Application/Storage -> Cookies.")
        print("     4. Paste cookies here as name=value, one per line; blank line ends input.")
        print()
        if url:
            webbrowser.open(url)
        return self._save_pasted_cookies(info)

    def _publisher_manual_login(self, info: dict) -> dict:
        url = info.get("test_url") or info.get("proxy_url")
        print(f"     1. Open the publisher site: {url}")
        print("     2. Choose institutional sign-in and complete authorized login.")
        print("     3. Export or copy cookies only if permitted by your institution/publisher.")
        print("     4. Paste cookies here as name=value, one per line; blank line ends input.")
        print()
        if url:
            webbrowser.open(url)
        return self._save_pasted_cookies(info)

    def _save_pasted_cookies(self, info: dict) -> dict:
        cookies = self._paste_cookies()
        if cookies:
            self._save_cookies(info["cookie_file"], cookies)
            print(f"     Cookie file saved: {info['cookie_file']}")
        return cookies

    def _paste_cookies(self) -> dict:
        lines = []
        while True:
            line = sys.stdin.readline().strip()
            if not line:
                break
            if "=" in line:
                key, value = line.split("=", 1)
                lines.append((key.strip(), value.strip()))
            elif "\t" in line:
                parts = line.split(maxsplit=1)
                if len(parts) == 2:
                    lines.append((parts[0].strip(), parts[1].strip().split(";")[0].strip()))

        return dict(lines) if lines else {}

    def try_download_with_cookies(self, url: str, cookies: dict) -> Optional[bytes]:
        """Try downloading a PDF with one cookie set."""
        try:
            resp = httpx.get(
                url,
                cookies=cookies,
                timeout=30,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 CodexReviewAgent/2.0"},
            )
            if resp.status_code == 200 and resp.content[:5] == b"%PDF-":
                return resp.content
        except Exception:
            pass
        return None

    def _load_cookies(self, rel_path: str) -> Optional[dict]:
        path = PROJECT_ROOT / rel_path
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("cookies", {})
        except Exception:
            return None

    def _save_cookies(self, rel_path: str, cookies: dict):
        path = PROJECT_ROOT / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "cookies": cookies,
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    def _is_valid(self, cookies: dict, test_url: Optional[str]) -> bool:
        """Check whether cookies still appear usable."""
        if not test_url or not cookies:
            return False
        try:
            resp = httpx.get(test_url, cookies=cookies, timeout=10, follow_redirects=True)
            login_markers = ["login", "sign in", "institution"]
            sample = resp.text[:5000].lower()
            return resp.status_code == 200 and len(resp.text) > 500 and not any(marker in sample for marker in login_markers)
        except Exception:
            return len(cookies) >= 5

    def status(self) -> dict:
        result = {}
        for inst_id, info in self.INSTITUTIONS.items():
            cookies = self.get_cookies(inst_id)
            result[inst_id] = {
                "name": info["name"],
                "authenticated": cookies is not None,
                "cookie_count": len(cookies) if cookies else 0,
            }
        return result


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Authorized institutional cookie manager")
    parser.add_argument("command", choices=["status", "login", "check"])
    parser.add_argument("--inst", choices=list(MultiInstitutionAuth.INSTITUTIONS.keys()), default=None)
    parser.add_argument("--url", default=None, help="PDF URL to test with valid cookies")
    args = parser.parse_args()

    auth = MultiInstitutionAuth()

    if args.command == "status":
        for inst_id, info in auth.status().items():
            state = "authenticated" if info["authenticated"] else "not authenticated"
            print(f"{inst_id}: {state} ({info['cookie_count']} cookies)")
        return 0

    if args.command == "login":
        if not args.inst:
            raise SystemExit(f"Please specify --inst: {', '.join(MultiInstitutionAuth.INSTITUTIONS)}")
        cookies = auth.manual_login(args.inst)
        print(f"Retrieved {len(cookies)} cookies")
        return 0

    if args.command == "check":
        all_cookies = auth.get_all_valid_cookies()
        url = args.url or "https://publisher.example.com/"
        print(f"Checking: {url}")
        for inst_id, cookies in all_cookies.items():
            result = auth.try_download_with_cookies(url, cookies)
            print(f"{inst_id}: {'PDF reachable' if result else 'not reachable'}")
        return 0

    raise SystemExit(f"Unknown command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
