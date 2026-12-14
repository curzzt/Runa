"""Isolated Playwright Persistent Browser Profile Pool for 12306, Ctrip, Fliggy, Meituan & Atour.

Security & compliance invariants:
- Each platform gets its own isolated Chromium persistent user-data directory under
  `RUNA_BROWSER_PROFILES_DIR/<platform>` (zero cookie export, zero cross-site session sharing).
- Never bypasses or solves CAPTCHAs, sliders, SMS codes, or login walls. When a verification
  gate is detected, immediately halts and reports takeover-required so Runa enters WAITING_HUMAN.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import runtime_config

logger = logging.getLogger("runa.browser_pool")

SUPPORTED_PLATFORMS = ("12306", "ctrip", "fliggy", "meituan", "atour")

PLATFORM_LOGIN_URLS: dict[str, str] = {
    "12306": "https://kyfw.12306.cn/otn/resources/login.html",
    "ctrip": "https://passport.ctrip.com/user/login",
    "fliggy": "https://login.taobao.com/member/login.jhtml?redirectURL=https%3A%2F%2Fwww.fliggy.com%2F",
    "meituan": "https://passport.meituan.com/account/unitivelogin",
    "atour": "https://www.yaduo.com/",
}

PLATFORM_HOME_URLS: dict[str, str] = {
    "12306": "https://kyfw.12306.cn/otn/leftTicket/init",
    "ctrip": "https://www.ctrip.com/",
    "fliggy": "https://www.fliggy.com/",
    "meituan": "https://hotel.meituan.com/",
    "atour": "https://www.yaduo.com/",
}

_CAPTCHA_OR_LOGIN_URL_SIGNALS = (
    "passport.ctrip.com",
    "login.taobao.com",
    "passport.meituan.com",
    "kyfw.12306.cn/otn/resources/login",
    "verify.meituan.com",
    "sec.ctrip.com",
    "baxia",
    "punish",
    "captcha",
    "verify",
    "antispider",
)

_CAPTCHA_OR_LOGIN_TEXT_SIGNALS = (
    "滑动验证",
    "请完成安全验证",
    "人机验证",
    "请按住滑块",
    "扫码登录",
    "账号密码登录",
    "手机号登录",
    "验证后继续访问",
    "访问过于频繁",
    "点击按钮进行验证",
)

_PLATFORM_LOCKS: dict[str, asyncio.Lock] = {p: asyncio.Lock() for p in SUPPORTED_PLATFORMS}
GLOBAL_CHROMIUM_SEMAPHORE = asyncio.Semaphore(1)
LOW_MEMORY_CHROMIUM_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-sync",
    "--mute-audio",
    "--no-first-run",
    "--js-flags=--max-old-space-size=192",
]


@dataclass
class CaptchaOrLoginWall:
    detected: bool
    kind: str  # NONE | LOGIN_REQUIRED | CAPTCHA_REQUIRED
    reason: str


def get_profile_dir(platform: str) -> Path:
    base = Path(runtime_config.runa_browser_profiles_dir).expanduser()
    safe_plat = platform.strip().lower()
    return base / safe_plat


def profile_exists_on_disk(platform: str) -> bool:
    p = get_profile_dir(platform)
    if not p.is_dir():
        return False
    return (p / ".runa_authorized").is_file()


def playwright_availability() -> dict[str, Any]:
    available = False
    try:
        import playwright.async_api  # noqa: F401

        available = True
    except Exception:
        available = False

    profile_status = {p: profile_exists_on_disk(p) for p in SUPPORTED_PLATFORMS}
    return {
        "available": available,
        "headless": runtime_config.playwright_headless,
        "profiles_dir": str(Path(runtime_config.runa_browser_profiles_dir).expanduser()),
        "isolated_profiles": len(SUPPORTED_PLATFORMS),
        "initialized_profiles": sum(1 for v in profile_status.values() if v),
        "profiles": profile_status,
    }


def detect_auth_or_captcha_wall(
    url: str,
    title: str = "",
    body_text: str = "",
) -> CaptchaOrLoginWall:
    """Detect login redirects or CAPTCHA/anti-bot verification walls without attempting bypass."""
    lower_url = (url or "").lower()
    for sig in _CAPTCHA_OR_LOGIN_URL_SIGNALS:
        if sig in lower_url:
            if any(k in sig for k in ("captcha", "verify", "sec.", "baxia", "punish", "antispider")):
                return CaptchaOrLoginWall(
                    detected=True,
                    kind="CAPTCHA_REQUIRED",
                    reason=f"目标页面触发安全人机验证 ({url[:90]})，Runa 严格禁止绕过验证，需本人接管完成。",
                )
            return CaptchaOrLoginWall(
                detected=True,
                kind="LOGIN_REQUIRED",
                reason=f"目标平台要求本人登录授权 ({url[:90]})，请通过本地隔离浏览器完成扫码登录后重试。",
            )

    snippet = f"{title}\n{body_text[:1800]}"
    # Only flag text signals when page has little real travel content (avoid false positives on header '登录' links)
    if len(body_text.strip()) < 1600:
        for kw in _CAPTCHA_OR_LOGIN_TEXT_SIGNALS:
            if kw in snippet:
                is_captcha = kw in ("滑动验证", "请完成安全验证", "人机验证", "请按住滑块", "验证后继续访问", "访问过于频繁", "点击按钮进行验证")
                return CaptchaOrLoginWall(
                    detected=True,
                    kind="CAPTCHA_REQUIRED" if is_captcha else "LOGIN_REQUIRED",
                    reason=f"页面出现「{kw}」提示，需本人在隔离浏览器中完成确认。",
                )

    return CaptchaOrLoginWall(detected=False, kind="NONE", reason="")


@asynccontextmanager
async def open_platform_page(
    platform: str,
    *,
    headless: bool | None = None,
    timeout_ms: int = 8000,
) -> AsyncIterator[Any]:
    """Open an isolated persistent Playwright Chromium page serialized safely for 1C2G hosts."""
    plat = platform.strip().lower()
    lock = _PLATFORM_LOCKS.setdefault(plat, asyncio.Lock())
    profile_dir = get_profile_dir(plat)
    profile_dir.mkdir(parents=True, exist_ok=True)
    use_headless = runtime_config.playwright_headless if headless is None else headless

    async with GLOBAL_CHROMIUM_SEMAPHORE, lock:
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            context = await pw.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=use_headless,
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                viewport={"width": 1280, "height": 800},
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                args=LOW_MEMORY_CHROMIUM_ARGS,
            )
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                page.set_default_timeout(timeout_ms)
                yield page
            finally:
                await context.close()


async def check_platform_live_session(platform: str) -> dict[str, Any]:
    """Non-intrusively inspect whether a platform's isolated Playwright profile is initialized and reachable."""
    plat = platform.strip().lower()
    p_dir = get_profile_dir(plat)
    initialized = profile_exists_on_disk(plat)
    login_url = PLATFORM_LOGIN_URLS.get(plat, "")
    home_url = PLATFORM_HOME_URLS.get(plat, "")

    if not initialized:
        return {
            "platform": plat,
            "profile_dir": str(p_dir),
            "profile_initialized": False,
            "session_status": "EXPIRED",
            "message": f"尚未初始化 {plat} 隔离浏览器登录态，请运行 `python scripts/login_platform.py --platform {plat}` 扫码登录。",
            "login_url": login_url,
        }

    try:
        async with open_platform_page(plat, headless=True, timeout_ms=12000) as page:
            await page.goto(home_url, wait_until="domcontentloaded", timeout=12000)
            await page.wait_for_timeout(1200)
            title = await page.title()
            body = await page.inner_text("body")
            wall = detect_auth_or_captcha_wall(page.url, title, body)
            if wall.detected:
                return {
                    "platform": plat,
                    "profile_dir": str(p_dir),
                    "profile_initialized": True,
                    "session_status": "LOCKED_CAPTCHA" if wall.kind == "CAPTCHA_REQUIRED" else "EXPIRED",
                    "current_url": page.url,
                    "page_title": title,
                    "message": wall.reason,
                    "login_url": login_url,
                }
            return {
                "platform": plat,
                "profile_dir": str(p_dir),
                "profile_initialized": True,
                "session_status": "AUTHORIZED",
                "current_url": page.url,
                "page_title": title,
                "message": f"{plat} 隔离浏览器会话探测正常。",
                "login_url": login_url,
            }
    except Exception as exc:
        return {
            "platform": plat,
            "profile_dir": str(p_dir),
            "profile_initialized": initialized,
            "session_status": "EXPIRED",
            "message": f"{plat} 实时会话探测失败: {str(exc)[:180]}",
            "login_url": login_url,
        }
