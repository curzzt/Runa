#!/usr/bin/env python3
"""Interactive Playwright Persistent Profile Login Helper for Runa.

Opens a headed Chromium browser backed by Runa's isolated per-platform profile
directory (`~/.runa/profiles/<platform>`) so you can log in manually (QR code / SMS)
to 12306, Ctrip, Fliggy, Meituan, or Atour once. Credentials stay strictly inside
your local Chromium profile directory and are never exported to LLMs or logs.

Usage:
  backend/.venv/bin/python scripts/login_platform.py --platform ctrip
  backend/.venv/bin/python scripts/login_platform.py --platform all
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.executors.browser_pool import (  # noqa: E402
    PLATFORM_LOGIN_URLS,
    SUPPORTED_PLATFORMS,
    get_profile_dir,
)


async def login_one(platform: str, account_id: str | None = None) -> None:
    from playwright.async_api import async_playwright

    profile_dir = get_profile_dir(platform, account_id=account_id)
    profile_dir.mkdir(parents=True, exist_ok=True)
    url = PLATFORM_LOGIN_URLS[platform]

    acc_label = f" (账号: {account_id})" if account_id else " (默认主控账号)"
    print(f"\n=== [{platform.upper()}]{acc_label} 正在打开隔离浏览器登录窗口 ===")
    print(f"Profile 持久化目录: {profile_dir}")
    print(f"目标登录地址: {url}")
    print("请在弹出的浏览器窗口中自行扫码或验证码登录；登录完成后回到终端按 Enter 保存并关闭窗口。\n")

    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            viewport={"width": 1366, "height": 900},
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.to_thread(
                input, f"[{platform.upper()}] 完成登录后按 Enter 键保存会话并关闭浏览器... "
            )
            (profile_dir / ".runa_authorized").write_text("authorized\n", encoding="utf-8")
            print(f"✅ [{platform.upper()}] 隔离浏览器会话已保存到 {profile_dir}")
        finally:
            await context.close()


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Runa 隔离浏览器登录助手（12306 / 携程 / 飞猪 / 美团 / 亚朵官方，支持多账号隔离）"
    )
    parser.add_argument(
        "--platform",
        required=True,
        choices=[*SUPPORTED_PLATFORMS, "all"],
        help="要登录的平台名称，或传入 all 依次登录全部 5 个平台",
    )
    parser.add_argument(
        "--account",
        default=None,
        help="可选：指定 Runa 账号 ID（如 acc_xxxx），留空则为默认主控账号初始化隔离登录态",
    )
    args = parser.parse_args()

    targets = list(SUPPORTED_PLATFORMS) if args.platform == "all" else [args.platform]
    for plat in targets:
        await login_one(plat, account_id=args.account)


if __name__ == "__main__":
    asyncio.run(main())
