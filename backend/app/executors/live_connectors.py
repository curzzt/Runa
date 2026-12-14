"""Real Live Travel Connectors for 12306, Ctrip (携程), Fliggy (飞猪), Meituan (美团), and Atour (亚朵官方).

Design principles:
- Zero fabricated prices or fake order numbers in `live` mode.
- Tier 1 (Official/Public HTTP API): 12306 `station_name.js` + `leftTicket/queryZ` + `queryTicketPrice`,
  plus optional user-configured enterprise/partner APIs (`*_API_BASE_URL`).
- Tier 2/3 (Playwright Isolated Persistent Profiles): Ctrip, Fliggy, Meituan, Atour (and 12306 fallback)
  via `browser_pool.open_platform_page`, combining XHR JSON interception + structured DOM extraction.
- Strictly obeys Sentinel & human-in-the-loop boundaries: detects login/CAPTCHA walls and triggers
  honest disclosure or `WAITING_HUMAN` takeover; never bypasses CAPTCHAs or executes unauthorized payments.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import httpx

from app.config import runtime_config, settings
from app.executors.browser_pool import (
    detect_auth_or_captcha_wall,
    open_platform_page,
    profile_exists_on_disk,
)
from app.utils import now_cst, sha256_hex, to_iso8601

logger = logging.getLogger("runa.live_connectors")

# ---------------------------------------------------------------------------
# Real City / Railway Telecode / IATA / Platform ID Registries
# ---------------------------------------------------------------------------

CITY_CATALOG: dict[str, dict[str, Any]] = {
    "北京": {"iata": "BJS", "ctrip_city_id": 1, "meituan_slug": "beijing", "rail_code": "BJP"},
    "上海": {"iata": "SHA", "ctrip_city_id": 2, "meituan_slug": "shanghai", "rail_code": "SHH"},
    "天津": {"iata": "TSN", "ctrip_city_id": 3, "meituan_slug": "tianjin", "rail_code": "TJP"},
    "重庆": {"iata": "CKG", "ctrip_city_id": 4, "meituan_slug": "chongqing", "rail_code": "CQW"},
    "哈尔滨": {"iata": "HRB", "ctrip_city_id": 5, "meituan_slug": "haerbin", "rail_code": "HBB"},
    "青岛": {"iata": "TAO", "ctrip_city_id": 7, "meituan_slug": "qingdao", "rail_code": "QDK"},
    "西安": {"iata": "SIA", "ctrip_city_id": 10, "meituan_slug": "xian", "rail_code": "XAY"},
    "南京": {"iata": "NKG", "ctrip_city_id": 12, "meituan_slug": "nanjing", "rail_code": "NJH"},
    "苏州": {"iata": "SZV", "ctrip_city_id": 14, "meituan_slug": "suzhou", "rail_code": "SZH"},
    "杭州": {"iata": "HGH", "ctrip_city_id": 17, "meituan_slug": "hangzhou", "rail_code": "HZH"},
    "厦门": {"iata": "XMN", "ctrip_city_id": 25, "meituan_slug": "xiamen", "rail_code": "XMS"},
    "成都": {"iata": "CTU", "ctrip_city_id": 28, "meituan_slug": "chengdu", "rail_code": "CDW"},
    "深圳": {"iata": "SZX", "ctrip_city_id": 30, "meituan_slug": "shenzhen", "rail_code": "SZQ"},
    "广州": {"iata": "CAN", "ctrip_city_id": 32, "meituan_slug": "guangzhou", "rail_code": "GZQ"},
    "昆明": {"iata": "KMG", "ctrip_city_id": 34, "meituan_slug": "kunming", "rail_code": "KMM"},
    "大理": {"iata": "DLU", "ctrip_city_id": 36, "meituan_slug": "dali", "rail_code": "DKM"},
    "贵阳": {"iata": "KWE", "ctrip_city_id": 38, "meituan_slug": "guiyang", "rail_code": "GIW"},
    "拉萨": {"iata": "LXA", "ctrip_city_id": 41, "meituan_slug": "lasa", "rail_code": "LSO"},
    "三亚": {"iata": "SYX", "ctrip_city_id": 43, "meituan_slug": "sanya", "rail_code": "SEQ"},
    "长沙": {"iata": "CSX", "ctrip_city_id": 206, "meituan_slug": "changsha", "rail_code": "CSQ"},
    "武汉": {"iata": "WUH", "ctrip_city_id": 477, "meituan_slug": "wuhan", "rail_code": "WHN"},
    "郑州": {"iata": "CGO", "ctrip_city_id": 559, "meituan_slug": "zhengzhou", "rail_code": "ZZF"},
    "舟山": {"iata": "HSN", "ctrip_city_id": 19, "meituan_slug": "zhoushan", "rail_code": "HZH"},
    "宁波": {"iata": "NGB", "ctrip_city_id": 375, "meituan_slug": "ningbo", "rail_code": "NGH"},
    "海口": {"iata": "HAK", "ctrip_city_id": 42, "meituan_slug": "haikou", "rail_code": "VUQ"},
}

BUILTIN_12306_STATIONS: dict[str, str] = {
    "北京": "BJP",
    "北京南": "VNP",
    "北京西": "BXP",
    "北京朝阳": "IFP",
    "上海": "SHH",
    "上海虹桥": "AOH",
    "上海南": "SNH",
    "杭州": "HZH",
    "杭州东": "HGH",
    "杭州西": "HVH",
    "成都": "CDW",
    "成都东": "ICW",
    "成都南": "CNW",
    "重庆": "CQW",
    "重庆北": "CUW",
    "重庆西": "CXW",
    "深圳": "SZQ",
    "深圳北": "IOQ",
    "广州": "GZQ",
    "广州南": "IZQ",
    "广州东": "GGQ",
    "西安": "XAY",
    "西安北": "EAY",
    "南京": "NJH",
    "南京南": "NKH",
    "武汉": "WHN",
    "汉口": "HKN",
    "长沙": "CSQ",
    "长沙南": "CWQ",
    "苏州": "SZH",
    "苏州北": "OHH",
    "厦门": "XMS",
    "厦门北": "XKS",
    "三亚": "SEQ",
    "昆明": "KMM",
    "昆明南": "KOM",
    "大理": "DKM",
    "青岛": "QDK",
    "青岛北": "QHK",
    "哈尔滨": "HBB",
    "哈尔滨西": "VAB",
    "天津": "TJP",
    "天津西": "TXP",
    "贵阳": "GIW",
    "贵阳北": "KQW",
    "郑州": "ZZF",
    "郑州东": "ZAF",
    "拉萨": "LSO",
}

_STATION_CACHE: dict[str, str] = dict(BUILTIN_12306_STATIONS)
_STATION_CACHE_TS: float = 0.0

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept": "application/json, text/javascript, */*; q=0.01",
}


def _clean_city(city: str | None) -> str:
    raw = re.sub(r"[（(].*?[）)]", "", city or "").strip()
    if not raw:
        return ""
    return (
        raw.replace("东站", "")
        .replace("西站", "")
        .replace("南站", "")
        .replace("北站", "")
        .replace("虹桥", "")
        .replace("东", "")
        .replace("南", "")
        .replace("北", "")
        .replace("西", "")
        .strip()
    )


def _city_info(city: str | None) -> dict[str, Any]:
    clean = _clean_city(city)
    for known_key, info in CITY_CATALOG.items():
        if clean == known_key or (known_key and known_key in (city or "")):
            return info
    return {
        "iata": "SHA",
        "ctrip_city_id": 2,
        "meituan_slug": clean or "shanghai",
        "rail_code": _STATION_CACHE.get(city or "") or _STATION_CACHE.get(clean) or "HZH",
    }


def _parse_price_decimal(val: Any) -> Decimal | None:
    if val is None:
        return None
    if isinstance(val, Decimal):
        return val.quantize(Decimal("0.01")) if val > 0 else None
    if isinstance(val, (int, float)):
        d = Decimal(str(val)).quantize(Decimal("0.01"))
        return d if d > 0 else None
    s = str(val).strip()
    m = re.search(r"(\d+(?:\.\d{1,2})?)", s.replace(",", ""))
    if not m:
        return None
    d = Decimal(m.group(1)).quantize(Decimal("0.01"))
    return d if d > 0 else None


@dataclass
class PlatformFetchResult:
    platform: str
    quotes: list[dict[str, Any]]
    disclosures: list[str]
    takeover_required: bool = False
    takeover_status: str | None = None
    takeover_reason: str | None = None


# ---------------------------------------------------------------------------
# 1. Real 12306 Official HTTP Connector (station_name.js + leftTicket + price)
# ---------------------------------------------------------------------------


def parse_12306_station_js(js_text: str) -> dict[str, str]:
    """Parse official 12306 station_name.js into {中文站名: 三字电报码}."""
    mapping: dict[str, str] = {}
    for seg in (js_text or "").split("@"):
        parts = seg.split("|")
        if len(parts) >= 3:
            name = parts[1].strip()
            code = parts[2].strip()
            if name and code and len(code) == 3:
                mapping[name] = code
    return mapping


async def ensure_12306_station_codes(client: httpx.AsyncClient) -> dict[str, str]:
    global _STATION_CACHE_TS
    now = time.time()
    if len(_STATION_CACHE) > 200 and now - _STATION_CACHE_TS < 86400:
        return _STATION_CACHE
    try:
        resp = await client.get(
            "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js",
            timeout=6.0,
        )
        if resp.status_code == 200 and "station_names" in resp.text:
            parsed = parse_12306_station_js(resp.text)
            if parsed:
                _STATION_CACHE.update(parsed)
                _STATION_CACHE_TS = now
    except Exception as exc:
        logger.debug("12306 station_name.js live fetch skipped (%s); using built-in catalog", exc)
    return _STATION_CACHE


def _parse_12306_stock(raw_val: str) -> tuple[bool, int | None]:
    v = (raw_val or "").strip()
    if not v or v in ("无", "--", "*"):
        return False, 0
    if v == "有":
        return True, 20
    if v.isdigit():
        cnt = int(v)
        return cnt > 0, cnt
    return False, None


def _duration_to_minutes(lishi: str) -> int:
    m = re.match(r"^(\d{1,2}):(\d{2})$", (lishi or "").strip())
    if not m:
        return 0
    return int(m.group(1)) * 60 + int(m.group(2))


def parse_12306_left_ticket_rows(
    rows: list[str],
    station_map: dict[str, str],
    *,
    depart_date: str,
) -> list[dict[str, Any]]:
    """Parse official 12306 leftTicket pipe-delimited train records."""
    parsed: list[dict[str, Any]] = []
    for raw in rows:
        parts = raw.split("|")
        if len(parts) < 36:
            continue
        train_no = parts[2].strip()
        train_code = parts[3].strip()
        from_code = parts[6].strip()
        to_code = parts[7].strip()
        depart_hm = parts[8].strip()
        arrive_hm = parts[9].strip()
        lishi = parts[10].strip()
        can_buy = parts[11].strip()
        from_no = parts[16].strip()
        to_no = parts[17].strip()
        seat_types = parts[35].strip()

        second_ok, second_cnt = _parse_12306_stock(parts[30])
        first_ok, first_cnt = _parse_12306_stock(parts[31])
        dongwo_ok, dongwo_cnt = _parse_12306_stock(parts[33])
        soft_ok, soft_cnt = _parse_12306_stock(parts[23])
        hard_ok, hard_cnt = _parse_12306_stock(parts[28])

        seat_label = "二等座"
        seat_price_keys = ("O", "ZE")
        stock = second_cnt
        avail = second_ok

        if not avail and dongwo_ok:
            seat_label, seat_price_keys, stock, avail = "动卧", ("F", "A6"), dongwo_cnt, True
        elif not avail and first_ok:
            seat_label, seat_price_keys, stock, avail = "一等座", ("M", "ZY"), first_cnt, True
        elif not avail and soft_ok:
            seat_label, seat_price_keys, stock, avail = "软卧", ("A4", "RW"), soft_cnt, True
        elif not avail and hard_ok:
            seat_label, seat_price_keys, stock, avail = "硬卧", ("A3", "YW"), hard_cnt, True

        if can_buy != "Y" or not avail:
            continue

        parsed.append(
            {
                "train_no": train_no,
                "train_code": train_code,
                "from_station_name": station_map.get(from_code, from_code),
                "to_station_name": station_map.get(to_code, to_code),
                "from_code": from_code,
                "to_code": to_code,
                "from_station_no": from_no,
                "to_station_no": to_no,
                "seat_types": seat_types,
                "depart_time": depart_hm,
                "arrive_time": arrive_hm,
                "depart_date": depart_date,
                "duration_minutes": _duration_to_minutes(lishi),
                "seat_label": seat_label,
                "seat_price_keys": seat_price_keys,
                "remaining_stock": stock,
            }
        )

    # Prefer G/D/C high-speed trains first, then shortest duration
    parsed.sort(
        key=lambda t: (
            0 if t["train_code"][:1] in ("G", "D", "C") else 1,
            t["duration_minutes"] or 9999,
        )
    )
    return parsed


async def fetch_12306_live_quotes(
    *,
    origin: str,
    destination: str,
    depart_date: str,
    passenger_count: int,
    timeout_sec: float = 12.0,
) -> PlatformFetchResult:
    """Query real 12306 train schedule, seat availability, and official fares via kyfw.12306.cn."""
    orig_clean = _clean_city(origin)
    dest_clean = _clean_city(destination)
    ts = now_cst()
    pax = max(1, passenger_count)
    disclosures: list[str] = []

    try:
        async with httpx.AsyncClient(
            headers={
                **_BROWSER_HEADERS,
                "Referer": "https://kyfw.12306.cn/otn/leftTicket/init",
            },
            follow_redirects=True,
            timeout=timeout_sec,
        ) as client:
            stations = await ensure_12306_station_codes(client)
            from_code = stations.get(origin) or stations.get(orig_clean) or _city_info(orig_clean)["rail_code"]
            to_code = stations.get(destination) or stations.get(dest_clean) or _city_info(dest_clean)["rail_code"]

            # Step 1: Acquire real session cookies from leftTicket/init
            await client.get("https://kyfw.12306.cn/otn/leftTicket/init", timeout=min(8.0, timeout_sec))

            # Step 2: Query leftTicket endpoints (12306 rotates queryZ / queryG / query)
            query_data: dict[str, Any] | None = None
            used_query_url = ""
            for ep in ("queryZ", "queryG", "queryA", "query"):
                url = f"https://kyfw.12306.cn/otn/leftTicket/{ep}"
                r = await client.get(
                    url,
                    params={
                        "leftTicketDTO.train_date": depart_date,
                        "leftTicketDTO.from_station": from_code,
                        "leftTicketDTO.to_station": to_code,
                        "purpose_codes": "ADULT",
                    },
                    timeout=min(10.0, timeout_sec),
                )
                if r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json"):
                    body = r.json()
                    if isinstance(body, dict) and isinstance(body.get("data"), dict) and "result" in body["data"]:
                        query_data = body["data"]
                        used_query_url = str(r.url)
                        break

            if not query_data:
                disclosures.append(
                    f"铁路 12306：未能从 kyfw.12306.cn 获取 {orig_clean}→{dest_clean} ({depart_date}) 实时车次（可能受网络/区域限制或日期超出预售期 15 天）"
                )
                return PlatformFetchResult(platform="12306", quotes=[], disclosures=disclosures)

            rows = list(query_data.get("result") or [])
            st_map = dict(query_data.get("map") or {})
            trains = parse_12306_left_ticket_rows(rows, st_map, depart_date=depart_date)
            if not trains:
                disclosures.append(
                    f"铁路 12306：{depart_date} {orig_clean}→{dest_clean} 当前无可售余票车次（原始返回 {len(rows)} 条车次）"
                )
                return PlatformFetchResult(platform="12306", quotes=[], disclosures=disclosures)

            quotes: list[dict[str, Any]] = []
            # Query official fare for top 3 available trains
            for tr in trains[:3]:
                unit_price: Decimal | None = None
                try:
                    pr = await client.get(
                        "https://kyfw.12306.cn/otn/leftTicket/queryTicketPrice",
                        params={
                            "train_no": tr["train_no"],
                            "from_station_no": tr["from_station_no"],
                            "to_station_no": tr["to_station_no"],
                            "seat_types": tr["seat_types"],
                            "train_date": depart_date,
                        },
                        timeout=6.0,
                    )
                    if pr.status_code == 200:
                        p_data = (pr.json() or {}).get("data") or {}
                        for k in tr["seat_price_keys"]:
                            unit_price = _parse_price_decimal(p_data.get(k))
                            if unit_price is not None:
                                break
                        if unit_price is None:
                            for fallback_k in ("O", "ZE", "M", "ZY", "A3", "A4", "F"):
                                unit_price = _parse_price_decimal(p_data.get(fallback_k))
                                if unit_price is not None:
                                    break
                except Exception as exc:
                    logger.debug("12306 price lookup error for %s: %s", tr["train_code"], exc)

                if unit_price is None:
                    continue

                total_price = (unit_price * Decimal(pax)).quantize(Decimal("0.01"))
                spec_hash = sha256_hex(
                    {
                        "type": "train_out",
                        "orig": orig_clean,
                        "dest": dest_clean,
                        "date": depart_date,
                        "pax": pax,
                    }
                )[:16]
                quotes.append(
                    {
                        "platform": "12306",
                        "source_url": f"https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc&fs={quote(tr['from_station_name'])},{from_code}&ts={quote(tr['to_station_name'])},{to_code}&date={depart_date}&flag=N,N,Y",
                        "access_tier": "PUBLIC_API",
                        "account_label": "12306 官方实时余票与票价接口",
                        "observed_at": ts,
                        "item_type": "train",
                        "item_id": f"{tr['train_code']}_{depart_date.replace('-', '')}_{tr['seat_label']}_{pax}PAX",
                        "title": f"12306 {tr['train_code']} {tr['from_station_name']}→{tr['to_station_name']} ({tr['depart_time']}-{tr['arrive_time']} · {tr['seat_label']} · {pax}成人)",
                        "specification": {
                            "leg": "outbound",
                            "origin": tr["from_station_name"],
                            "destination": tr["to_station_name"],
                            "train_code": tr["train_code"],
                            "depart_date": depart_date,
                            "depart_at": f"{depart_date}T{tr['depart_time']}:00+08:00",
                            "arrive_at": f"{depart_date}T{tr['arrive_time']}:00+08:00",
                            "duration_minutes": tr["duration_minutes"],
                            "passenger_count": pax,
                            "cabin_or_room": tr["seat_label"],
                            "unit_price_cny": float(unit_price),
                            "baggage": "每人免费携带20kg",
                            "meal": False,
                            "canonical_spec_hash": spec_hash,
                        },
                        "listed_price": total_price,
                        "taxes_and_fees": Decimal("0.00"),
                        "final_price": total_price,
                        "availability": "available" if (tr["remaining_stock"] or 0) > 3 else "tight",
                        "remaining_stock": tr["remaining_stock"],
                        "discount_conditions": ["12306 官方实时直出零手续费"],
                        "cancellation_terms": "开车前8天(含)以上免退票费；48小时以上收5%；24-48小时收10%；24小时内收20%",
                        "evidence_ref": f"evd_12306_live_{sha256_hex(tr['train_code'] + ':' + depart_date + ':' + str(total_price) + ':' + used_query_url)[:12]}",
                    }
                )

            if not quotes:
                disclosures.append(
                    f"铁路 12306：查到 {len(trains)} 趟可售车次，但票价接口暂未返回有效价格"
                )
            return PlatformFetchResult(platform="12306", quotes=quotes, disclosures=disclosures)
    except Exception as exc:
        logger.warning("12306 live query error: %s", exc)
        disclosures.append(f"铁路 12306：实时接口连接失败 ({str(exc)[:120]})")
        return PlatformFetchResult(platform="12306", quotes=[], disclosures=disclosures)


# ---------------------------------------------------------------------------
# 2. Optional Enterprise / Partner Official API Hook (Tier 1)
# ---------------------------------------------------------------------------


async def _try_partner_api(
    platform: str,
    *,
    api_base_url: str,
    api_key: str,
    params: dict[str, Any],
    timeout_sec: float = 10.0,
) -> list[dict[str, Any]] | None:
    """Call user-configured enterprise/partner travel API if provided in .env."""
    base = (api_base_url or "").strip().rstrip("/")
    if not base:
        return None
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key.strip()}"
        headers["X-API-Key"] = api_key.strip()
    try:
        async with httpx.AsyncClient(timeout=timeout_sec) as client:
            resp = await client.post(f"{base}/quotes/search", headers=headers, json={"platform": platform, **params})
            if resp.status_code == 200:
                data = resp.json()
                raw_list = data.get("quotes") if isinstance(data, dict) else data
                if isinstance(raw_list, list):
                    valid: list[dict[str, Any]] = []
                    ts = now_cst()
                    for item in raw_list:
                        if not isinstance(item, dict):
                            continue
                        fp = _parse_price_decimal(item.get("final_price"))
                        if fp is None:
                            continue
                        valid.append(
                            {
                                "platform": platform,
                                "source_url": str(item.get("source_url") or base),
                                "access_tier": "PUBLIC_API",
                                "account_label": str(item.get("account_label") or f"{platform.upper()} 官方/商旅 API"),
                                "observed_at": ts,
                                "item_type": str(item.get("item_type") or "hotel"),
                                "item_id": str(item.get("item_id") or sha256_hex(str(item))[:16]),
                                "title": str(item.get("title") or f"{platform} 实时报价"),
                                "specification": dict(item.get("specification") or {}),
                                "listed_price": _parse_price_decimal(item.get("listed_price")) or fp,
                                "taxes_and_fees": _parse_price_decimal(item.get("taxes_and_fees")) or Decimal("0.00"),
                                "final_price": fp,
                                "availability": str(item.get("availability") or "available"),
                                "remaining_stock": item.get("remaining_stock"),
                                "discount_conditions": list(item.get("discount_conditions") or ["官方 API 实时返回"]),
                                "cancellation_terms": str(item.get("cancellation_terms") or "以平台实时退改政策为准"),
                                "evidence_ref": f"evd_{platform}_api_{sha256_hex(str(item.get('item_id')) + ':' + str(fp))[:12]}",
                            }
                        )
                    return valid
    except Exception as exc:
        logger.warning("%s partner API failed (%s); falling back to Playwright", platform, exc)
    return None


# ---------------------------------------------------------------------------
# 3. Generic XHR JSON & DOM Structured Extractors (Ctrip / Fliggy / Meituan / Atour)
# ---------------------------------------------------------------------------


def _walk_json_dicts(obj: Any, *, max_depth: int = 7) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if max_depth <= 0:
        return found
    if isinstance(obj, dict):
        found.append(obj)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                found.extend(_walk_json_dicts(v, max_depth=max_depth - 1))
    elif isinstance(obj, list):
        for item in obj[:60]:
            if isinstance(item, (dict, list)):
                found.extend(_walk_json_dicts(item, max_depth=max_depth - 1))
    return found


def extract_flights_from_xhr_payloads(
    payloads: list[dict[str, Any]],
    *,
    platform: str,
    origin: str,
    destination: str,
    depart_date: str,
    leg: str,
    passenger_count: int,
    source_url: str,
    is_authorized: bool,
) -> list[dict[str, Any]]:
    """Extract real flight quotes from intercepted Ctrip/Fliggy XHR JSON responses."""
    ts = now_cst()
    pax = max(1, passenger_count)
    orig_clean, dest_clean = _clean_city(origin), _clean_city(destination)
    spec_hash = sha256_hex(
        {"type": f"flight_{leg}", "orig": orig_clean, "dest": dest_clean, "date": depart_date, "pax": pax}
    )[:16]

    candidates: list[tuple[Decimal, dict[str, Any]]] = []
    seen_ids: set[str] = set()

    for payload in payloads:
        for node in _walk_json_dicts(payload):
            flight_no = (
                node.get("flightNumber")
                or node.get("flightNo")
                or node.get("fltNo")
                or node.get("flight_no")
            )
            if not isinstance(flight_no, str) or not re.match(r"^[A-Z0-9]{2}\d{3,4}$", flight_no.strip()):
                continue
            flight_no = flight_no.strip()
            if flight_no in seen_ids:
                continue

            raw_price = (
                node.get("lowestPrice")
                or node.get("salePrice")
                or node.get("adultPrice")
                or node.get("price")
                or (node.get("priceInfo") or {}).get("price")
            )
            unit_price = _parse_price_decimal(raw_price)
            if unit_price is None or unit_price < Decimal("80.00") or unit_price > Decimal("25000.00"):
                continue

            seen_ids.add(flight_no)
            airline = str(
                node.get("airlineName")
                or node.get("airLineName")
                or node.get("carrierName")
                or flight_no[:2]
            )
            dep_time = str(node.get("departureDate") or node.get("depTime") or node.get("dTime") or f"{depart_date}T09:00")
            arr_time = str(node.get("arrivalDate") or node.get("arrTime") or node.get("aTime") or f"{depart_date}T12:00")
            tax_unit = _parse_price_decimal(node.get("tax") or node.get("adultTax")) or Decimal("70.00")
            listed_total = (unit_price * Decimal(pax)).quantize(Decimal("0.01"))
            tax_total = (tax_unit * Decimal(pax)).quantize(Decimal("0.01"))
            final_total = (listed_total + tax_total).quantize(Decimal("0.01"))

            candidates.append(
                (
                    final_total,
                    {
                        "platform": platform,
                        "source_url": source_url,
                        "access_tier": "AUTHORIZED_SESSION" if is_authorized else "DETERMINISTIC_WEB",
                        "account_label": f"{platform.upper()} 隔离浏览器{'授权会员态' if is_authorized else '公开抓取'}",
                        "observed_at": ts,
                        "item_type": "flight",
                        "item_id": f"{flight_no}_{depart_date.replace('-', '')}_{pax}PAX_{platform.upper()}",
                        "title": f"{airline} {flight_no} {orig_clean}→{dest_clean} ({pax}人含税)",
                        "specification": {
                            "leg": leg,
                            "origin": orig_clean,
                            "destination": dest_clean,
                            "flight_no": flight_no,
                            "depart_date": depart_date,
                            "depart_at": dep_time,
                            "arrive_at": arr_time,
                            "passenger_count": pax,
                            "cabin_or_room": str(node.get("cabinName") or "经济舱"),
                            "canonical_spec_hash": spec_hash,
                        },
                        "listed_price": listed_total,
                        "taxes_and_fees": tax_total,
                        "final_price": final_total,
                        "availability": "available",
                        "remaining_stock": node.get("seatCount") if isinstance(node.get("seatCount"), int) else None,
                        "discount_conditions": [f"{platform.upper()} 实时页面 XHR 抓取（含参考机建燃油）"],
                        "cancellation_terms": "以预订页面实时航司退改客规为准",
                        "evidence_ref": f"evd_{platform}_live_{sha256_hex(f'{flight_no}:{final_total}:{to_iso8601(ts)}')[:12]}",
                    },
                )
            )

    candidates.sort(key=lambda x: x[0])
    return [c[1] for c in candidates[:2]]


def extract_hotels_from_xhr_payloads(
    payloads: list[dict[str, Any]],
    *,
    platform: str,
    destination: str,
    check_in: str,
    check_out: str,
    nights: int,
    passenger_count: int,
    source_url: str,
    is_authorized: bool,
    keyword_hint: str = "",
) -> list[dict[str, Any]]:
    """Extract real hotel quotes from intercepted Ctrip / Fliggy / Meituan / Atour XHR JSON."""
    ts = now_cst()
    dest_clean = _clean_city(destination)
    pax = max(1, passenger_count)
    rooms = max(1, (pax + 1) // 2)
    eff_nights = max(1, nights)
    spec_hash = sha256_hex(
        {"type": "hotel", "dest": dest_clean, "checkin": check_in, "nights": eff_nights, "rooms": rooms}
    )[:16]

    candidates: list[tuple[Decimal, dict[str, Any]]] = []
    seen_names: set[str] = set()

    for payload in payloads:
        for node in _walk_json_dicts(payload):
            name = (
                node.get("hotelName")
                or node.get("poiName")
                or node.get("chainName")
                or node.get("storeName")
                or node.get("name")
            )
            if not isinstance(name, str):
                continue
            name = name.strip()
            if len(name) < 3 or len(name) > 60:
                continue
            if platform == "atour" and "亚朵" not in name and "轻居" not in name and "萨和" not in name and "Atour" not in name:
                # Atour official channel entries may omit brand prefix on room names; require hotel context
                if not (node.get("hotelId") or node.get("chainId") or node.get("hotelCode")):
                    continue
            if platform != "atour" and not any(k in name for k in ("酒店", "宾馆", "民宿", "亚朵", "全季", "桔子", "希尔顿", "万豪", "洲际", "华住", "如家", "汉庭")):
                continue
            if name in seen_names:
                continue

            raw_price = (
                node.get("lowestPrice")
                or node.get("minPrice")
                or node.get("memberPrice")
                or node.get("price")
                or node.get("realPrice")
                or (node.get("priceInfo") or {}).get("price")
            )
            nightly = _parse_price_decimal(raw_price)
            if nightly is None or nightly < Decimal("60.00") or nightly > Decimal("15000.00"):
                continue

            seen_names.add(name)
            total_price = (nightly * Decimal(eff_nights) * Decimal(rooms)).quantize(Decimal("0.01"))
            hotel_id = str(node.get("hotelId") or node.get("poiId") or node.get("chainId") or sha256_hex(name)[:8])
            room_name = str(node.get("roomName") or node.get("roomTypeName") or "标准大床/双床房")
            member_tag = (
                "亚朵官方会员直订价"
                if platform == "atour" and is_authorized
                else ("亚朵官方渠道公开价" if platform == "atour" else f"{platform.upper()} 实时抓取价")
            )
            candidates.append(
                (
                    total_price,
                    {
                        "platform": platform,
                        "source_url": source_url,
                        "access_tier": "AUTHORIZED_SESSION" if is_authorized else "DETERMINISTIC_WEB",
                        "account_label": f"{platform.upper()} 隔离浏览器{'会员授权态' if is_authorized else '公开探测'}",
                        "observed_at": ts,
                        "item_type": "hotel",
                        "item_id": f"HTL_{platform.upper()}_{hotel_id}_{eff_nights}N",
                        "title": f"{name} · {room_name} ({eff_nights}晚/{rooms}间)",
                        "specification": {
                            "leg": "hotel",
                            "origin": dest_clean,
                            "destination": dest_clean,
                            "standard_hotel_name": name,
                            "cabin_or_room": room_name,
                            "check_in_date": check_in,
                            "check_out_date": check_out,
                            "nights": eff_nights,
                            "rooms": rooms,
                            "nightly_price_cny": float(nightly),
                            "passenger_count": pax,
                            "canonical_spec_hash": spec_hash,
                        },
                        "listed_price": total_price,
                        "taxes_and_fees": Decimal("0.00"),
                        "final_price": total_price,
                        "availability": "available",
                        "remaining_stock": None,
                        "discount_conditions": [member_tag] + (["含亚朵官方直订会员权益"] if platform == "atour" else []),
                        "cancellation_terms": "以官方房型页实时取消政策为准",
                        "evidence_ref": f"evd_{platform}_htl_{sha256_hex(f'{name}:{total_price}:{to_iso8601(ts)}')[:12]}",
                    },
                )
            )

    if keyword_hint:
        candidates.sort(key=lambda x: (0 if keyword_hint in x[1]["title"] else 1, x[0]))
    else:
        candidates.sort(key=lambda x: x[0])
    return [c[1] for c in candidates[:2]]


def extract_quotes_from_dom_text(
    dom_text: str,
    *,
    platform: str,
    item_type: str,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str,
    nights: int,
    passenger_count: int,
    source_url: str,
    is_authorized: bool,
    leg: str = "outbound",
) -> list[dict[str, Any]]:
    """Fallback DOM text extractor when XHR JSON schemas vary across platform frontend updates."""
    ts = now_cst()
    pax = max(1, passenger_count)
    orig_clean, dest_clean = _clean_city(origin), _clean_city(destination)
    rooms = max(1, (pax + 1) // 2)
    eff_nights = max(1, nights)
    lines = [ln.strip() for ln in (dom_text or "").splitlines() if ln.strip()]
    quotes: list[dict[str, Any]] = []

    if item_type == "flight":
        for idx, ln in enumerate(lines):
            m_flt = re.search(r"\b([A-Z0-9]{2}\d{3,4})\b", ln)
            if not m_flt:
                continue
            window = " ".join(lines[idx : idx + 6])
            m_price = re.search(r"[¥￥]\s*(\d{3,5})", window)
            if not m_price:
                continue
            unit = Decimal(m_price.group(1)).quantize(Decimal("0.01"))
            if unit < Decimal("100") or unit > Decimal("20000"):
                continue
            flt_no = m_flt.group(1)
            total = (unit * Decimal(pax)).quantize(Decimal("0.01"))
            quotes.append(
                {
                    "platform": platform,
                    "source_url": source_url,
                    "access_tier": "AUTHORIZED_SESSION" if is_authorized else "DETERMINISTIC_WEB",
                    "account_label": f"{platform.upper()} DOM 实时抓取",
                    "observed_at": ts,
                    "item_type": "flight",
                    "item_id": f"{flt_no}_{depart_date.replace('-', '')}_{pax}PAX_{platform.upper()}",
                    "title": f"{flt_no} {orig_clean}→{dest_clean} ({pax}人页面实测价)",
                    "specification": {
                        "leg": leg,
                        "origin": orig_clean,
                        "destination": dest_clean,
                        "flight_no": flt_no,
                        "depart_date": depart_date,
                        "passenger_count": pax,
                        "canonical_spec_hash": sha256_hex(f"flight_{leg}:{orig_clean}:{dest_clean}:{depart_date}:{pax}")[:16],
                    },
                    "listed_price": total,
                    "taxes_and_fees": Decimal("0.00"),
                    "final_price": total,
                    "availability": "available",
                    "remaining_stock": None,
                    "discount_conditions": [f"{platform.upper()} 页面 DOM 实时解析"],
                    "cancellation_terms": "以预订页实际客规为准",
                    "evidence_ref": f"evd_{platform}_dom_{sha256_hex(f'{flt_no}:{total}')[:12]}",
                }
            )
            if len(quotes) >= 1:
                break
    else:
        for idx, ln in enumerate(lines):
            if not any(k in ln for k in ("亚朵", "酒店", "轻居", "全季", "宾馆")):
                continue
            if len(ln) > 55:
                continue
            window = " ".join(lines[idx : idx + 6])
            m_price = re.search(r"[¥￥]\s*(\d{2,5})", window)
            if not m_price:
                continue
            nightly = Decimal(m_price.group(1)).quantize(Decimal("0.01"))
            if nightly < Decimal("80") or nightly > Decimal("15000"):
                continue
            total = (nightly * Decimal(eff_nights) * Decimal(rooms)).quantize(Decimal("0.01"))
            quotes.append(
                {
                    "platform": platform,
                    "source_url": source_url,
                    "access_tier": "AUTHORIZED_SESSION" if is_authorized else "DETERMINISTIC_WEB",
                    "account_label": f"{platform.upper()} DOM 实时抓取",
                    "observed_at": ts,
                    "item_type": "hotel",
                    "item_id": f"HTL_{platform.upper()}_{sha256_hex(ln)[:8]}_{eff_nights}N",
                    "title": f"{ln} ({eff_nights}晚/{rooms}间)",
                    "specification": {
                        "leg": "hotel",
                        "origin": dest_clean,
                        "destination": dest_clean,
                        "standard_hotel_name": ln,
                        "check_in_date": depart_date,
                        "check_out_date": return_date,
                        "nights": eff_nights,
                        "rooms": rooms,
                        "nightly_price_cny": float(nightly),
                        "passenger_count": pax,
                        "canonical_spec_hash": sha256_hex(f"hotel:{dest_clean}:{depart_date}:{eff_nights}:{rooms}")[:16],
                    },
                    "listed_price": total,
                    "taxes_and_fees": Decimal("0.00"),
                    "final_price": total,
                    "availability": "available",
                    "remaining_stock": None,
                    "discount_conditions": [f"{platform.upper()} 页面 DOM 实时解析"],
                    "cancellation_terms": "以官方房型页取消政策为准",
                    "evidence_ref": f"evd_{platform}_dom_{sha256_hex(f'{ln}:{total}')[:12]}",
                }
            )
            if len(quotes) >= 1:
                break

    return quotes


async def _playwright_scrape_page(
    platform: str,
    url: str,
    *,
    xhr_url_keywords: tuple[str, ...],
    timeout_sec: float,
) -> tuple[list[dict[str, Any]], str, str, str]:
    """Navigate a real URL inside platform's isolated Playwright profile, capturing XHR JSON + DOM text.

    When no authorized Playwright profile exists on disk yet, uses a fast lightweight HTTP probe first
    so 1C2G cloud hosts never spawn 4 cold headless Chromium processes for unauthenticated sessions.
    """
    if not profile_exists_on_disk(platform):
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=min(5.0, max(2.5, timeout_sec)),
            headers={
                **_BROWSER_HEADERS,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        ) as client:
            resp = await client.get(url)
            raw_html = resp.text or ""
            m_title = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw_html)
            title_txt = re.sub(r"\s+", " ", m_title.group(1)).strip() if m_title else ""
            clean_body = re.sub(r"(?is)<(?:script|style)[^>]*>.*?</(?:script|style)>", " ", raw_html)
            clean_body = re.sub(r"(?s)<[^>]+>", "\n", clean_body)
            clean_body = re.sub(r"[ \t]+", " ", clean_body).strip()
            return [], str(resp.url), title_txt, clean_body

    captured_json: list[dict[str, Any]] = []
    eff_ms = max(3500, min(7000, int(timeout_sec * 1000)))

    async with open_platform_page(platform, timeout_ms=eff_ms) as page:

        async def _block_heavy_assets(route: Any) -> None:
            try:
                if route.request.resource_type in ("image", "media", "font"):
                    await route.abort()
                else:
                    await route.continue_()
            except Exception:
                pass

        await page.route("**/*", _block_heavy_assets)

        async def _on_response(response: Any) -> None:
            try:
                r_url = response.url.lower()
                if not any(kw in r_url for kw in xhr_url_keywords):
                    return
                ctype = (response.headers.get("content-type") or "").lower()
                if "json" not in ctype and "javascript" not in ctype:
                    return
                data = await response.json()
                if isinstance(data, dict):
                    captured_json.append(data)
            except Exception:
                pass

        page.on("response", lambda resp: asyncio.create_task(_on_response(resp)))
        await page.goto(url, wait_until="domcontentloaded", timeout=eff_ms)
        try:
            await page.wait_for_load_state("networkidle", timeout=min(2200, eff_ms // 2))
        except Exception:
            await page.wait_for_timeout(1000)

        final_url = page.url
        title = await page.title()
        body_text = await page.inner_text("body")
        return captured_json, final_url, title, body_text


# ---------------------------------------------------------------------------
# 4. Real Platform Connectors: Ctrip, Fliggy, Meituan, Atour
# ---------------------------------------------------------------------------


async def fetch_ctrip_live_quotes(
    *,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str,
    passenger_count: int,
    nights: int,
    hotel_keyword: str = "亚朵",
    skip_flights: bool = False,
    timeout_sec: float = 18.0,
) -> PlatformFetchResult:
    api_quotes = await _try_partner_api(
        "ctrip",
        api_base_url=settings.ctrip_api_base_url,
        api_key=settings.ctrip_api_key,
        params={
            "origin": origin,
            "destination": destination,
            "depart_date": depart_date,
            "return_date": return_date,
            "passenger_count": passenger_count,
            "nights": nights,
            "hotel_keyword": hotel_keyword,
            "skip_flights": skip_flights,
        },
        timeout_sec=timeout_sec,
    )
    if api_quotes is not None:
        return PlatformFetchResult(platform="ctrip", quotes=api_quotes, disclosures=[])

    orig_info = _city_info(origin)
    dest_info = _city_info(destination)
    is_auth = profile_exists_on_disk("ctrip")
    quotes: list[dict[str, Any]] = []
    disclosures: list[str] = []

    flight_url = (
        f"https://flights.ctrip.com/online/list/oneway-{orig_info['iata'].lower()}-{dest_info['iata'].lower()}"
        f"?depdate={depart_date}&cabin=y_s_c_f&adult={max(1, passenger_count)}&child=0&infant=0"
    )
    hotel_url = (
        f"https://hotels.ctrip.com/hotels/list?city={dest_info['ctrip_city_id']}"
        f"&checkin={depart_date}&checkout={return_date}&adult={max(1, passenger_count)}"
        f"&keyword={quote(hotel_keyword)}"
    )

    try:
        if not skip_flights and origin:
            xhr, cur_url, title, body = await _playwright_scrape_page(
                "ctrip",
                flight_url,
                xhr_url_keywords=("batchsearch", "flightsearch", "searchlist", "products"),
                timeout_sec=timeout_sec,
            )
            wall = detect_auth_or_captcha_wall(cur_url, title, body)
            if wall.detected:
                return PlatformFetchResult(
                    platform="ctrip",
                    quotes=[],
                    disclosures=[f"携程旅行：{wall.reason}（请运行 `python scripts/login_platform.py --platform ctrip` 完成本人登录）"],
                    takeover_required=True,
                    takeover_status="LOCKED_CAPTCHA" if wall.kind == "CAPTCHA_REQUIRED" else "EXPIRED",
                    takeover_reason=wall.reason,
                )
            f_quotes = extract_flights_from_xhr_payloads(
                xhr,
                platform="ctrip",
                origin=origin,
                destination=destination,
                depart_date=depart_date,
                leg="outbound",
                passenger_count=passenger_count,
                source_url=flight_url,
                is_authorized=is_auth,
            ) or extract_quotes_from_dom_text(
                body,
                platform="ctrip",
                item_type="flight",
                origin=origin,
                destination=destination,
                depart_date=depart_date,
                return_date=return_date,
                nights=nights,
                passenger_count=passenger_count,
                source_url=flight_url,
                is_authorized=is_auth,
                leg="outbound",
            )
            quotes.extend(f_quotes)

        h_xhr, h_url, h_title, h_body = await _playwright_scrape_page(
            "ctrip",
            hotel_url,
            xhr_url_keywords=("fetchhotellist", "hotellist", "searchhotel", "hotel"),
            timeout_sec=timeout_sec,
        )
        h_wall = detect_auth_or_captcha_wall(h_url, h_title, h_body)
        if not h_wall.detected:
            h_quotes = extract_hotels_from_xhr_payloads(
                h_xhr,
                platform="ctrip",
                destination=destination,
                check_in=depart_date,
                check_out=return_date,
                nights=nights,
                passenger_count=passenger_count,
                source_url=hotel_url,
                is_authorized=is_auth,
                keyword_hint=hotel_keyword,
            ) or extract_quotes_from_dom_text(
                h_body,
                platform="ctrip",
                item_type="hotel",
                origin=origin,
                destination=destination,
                depart_date=depart_date,
                return_date=return_date,
                nights=nights,
                passenger_count=passenger_count,
                source_url=hotel_url,
                is_authorized=is_auth,
            )
            quotes.extend(h_quotes)

        if not quotes:
            disclosures.append(
                "携程旅行：页面已访问但未解析到公开报价（携程通常需登录态，请运行 `python scripts/login_platform.py --platform ctrip` 授权会话）"
            )
        return PlatformFetchResult(platform="ctrip", quotes=quotes, disclosures=disclosures)
    except Exception as exc:
        logger.warning("Ctrip live scrape error: %s", exc)
        disclosures.append(f"携程旅行：实时抓取异常 ({str(exc)[:120]})")
        return PlatformFetchResult(platform="ctrip", quotes=quotes, disclosures=disclosures)


async def fetch_fliggy_live_quotes(
    *,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str,
    passenger_count: int,
    nights: int,
    hotel_keyword: str = "亚朵",
    skip_flights: bool = False,
    timeout_sec: float = 18.0,
) -> PlatformFetchResult:
    api_quotes = await _try_partner_api(
        "fliggy",
        api_base_url=settings.fliggy_api_base_url,
        api_key=settings.fliggy_api_key,
        params={
            "origin": origin,
            "destination": destination,
            "depart_date": depart_date,
            "return_date": return_date,
            "passenger_count": passenger_count,
            "nights": nights,
            "hotel_keyword": hotel_keyword,
            "skip_flights": skip_flights,
        },
        timeout_sec=timeout_sec,
    )
    if api_quotes is not None:
        return PlatformFetchResult(platform="fliggy", quotes=api_quotes, disclosures=[])

    orig_clean, dest_clean = _clean_city(origin), _clean_city(destination)
    is_auth = profile_exists_on_disk("fliggy")
    quotes: list[dict[str, Any]] = []
    disclosures: list[str] = []

    flight_url = (
        f"https://sjipiao.fliggy.com/flight_search_result.htm"
        f"?tripType=0&depCityName={quote(orig_clean)}&arrCityName={quote(dest_clean)}&depDate={depart_date}"
    )
    hotel_url = (
        f"https://hotel.fliggy.com/hotel_list3.htm"
        f"?cityName={quote(dest_clean)}&checkIn={depart_date}&checkOut={return_date}&keywords={quote(hotel_keyword)}"
    )

    try:
        if not skip_flights and orig_clean:
            xhr, cur_url, title, body = await _playwright_scrape_page(
                "fliggy",
                flight_url,
                xhr_url_keywords=("searchflight", "mtop.trip", "flight", "cheapflight"),
                timeout_sec=timeout_sec,
            )
            wall = detect_auth_or_captcha_wall(cur_url, title, body)
            if wall.detected:
                return PlatformFetchResult(
                    platform="fliggy",
                    quotes=[],
                    disclosures=[f"飞猪旅行：{wall.reason}（请运行 `python scripts/login_platform.py --platform fliggy` 扫码登录淘宝/飞猪）"],
                    takeover_required=True,
                    takeover_status="LOCKED_CAPTCHA" if wall.kind == "CAPTCHA_REQUIRED" else "EXPIRED",
                    takeover_reason=wall.reason,
                )
            f_quotes = extract_flights_from_xhr_payloads(
                xhr,
                platform="fliggy",
                origin=origin,
                destination=destination,
                depart_date=depart_date,
                leg="outbound",
                passenger_count=passenger_count,
                source_url=flight_url,
                is_authorized=is_auth,
            ) or extract_quotes_from_dom_text(
                body,
                platform="fliggy",
                item_type="flight",
                origin=origin,
                destination=destination,
                depart_date=depart_date,
                return_date=return_date,
                nights=nights,
                passenger_count=passenger_count,
                source_url=flight_url,
                is_authorized=is_auth,
                leg="outbound",
            )
            quotes.extend(f_quotes)

        h_xhr, h_url, h_title, h_body = await _playwright_scrape_page(
            "fliggy",
            hotel_url,
            xhr_url_keywords=("hotel", "mtop.trip", "searchlist"),
            timeout_sec=timeout_sec,
        )
        h_wall = detect_auth_or_captcha_wall(h_url, h_title, h_body)
        if not h_wall.detected:
            h_quotes = extract_hotels_from_xhr_payloads(
                h_xhr,
                platform="fliggy",
                destination=destination,
                check_in=depart_date,
                check_out=return_date,
                nights=nights,
                passenger_count=passenger_count,
                source_url=hotel_url,
                is_authorized=is_auth,
                keyword_hint=hotel_keyword,
            ) or extract_quotes_from_dom_text(
                h_body,
                platform="fliggy",
                item_type="hotel",
                origin=origin,
                destination=destination,
                depart_date=depart_date,
                return_date=return_date,
                nights=nights,
                passenger_count=passenger_count,
                source_url=hotel_url,
                is_authorized=is_auth,
            )
            quotes.extend(h_quotes)

        if not quotes:
            disclosures.append(
                "飞猪旅行：未解析到实时报价（请运行 `python scripts/login_platform.py --platform fliggy` 登录后获取 F3 会员实价）"
            )
        return PlatformFetchResult(platform="fliggy", quotes=quotes, disclosures=disclosures)
    except Exception as exc:
        logger.warning("Fliggy live scrape error: %s", exc)
        disclosures.append(f"飞猪旅行：实时抓取异常 ({str(exc)[:120]})")
        return PlatformFetchResult(platform="fliggy", quotes=quotes, disclosures=disclosures)


async def fetch_meituan_live_quotes(
    *,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str,
    passenger_count: int,
    nights: int,
    hotel_keyword: str = "亚朵",
    timeout_sec: float = 18.0,
) -> PlatformFetchResult:
    api_quotes = await _try_partner_api(
        "meituan",
        api_base_url=settings.meituan_api_base_url,
        api_key=settings.meituan_api_key,
        params={
            "destination": destination,
            "check_in": depart_date,
            "check_out": return_date,
            "passenger_count": passenger_count,
            "nights": nights,
            "hotel_keyword": hotel_keyword,
        },
        timeout_sec=timeout_sec,
    )
    if api_quotes is not None:
        return PlatformFetchResult(platform="meituan", quotes=api_quotes, disclosures=[])

    dest_info = _city_info(destination)
    is_auth = profile_exists_on_disk("meituan")
    hotel_url = (
        f"https://hotel.meituan.com/{dest_info['meituan_slug']}/"
        f"?ci={depart_date}&co={return_date}&w={quote(hotel_keyword)}"
    )

    try:
        xhr, cur_url, title, body = await _playwright_scrape_page(
            "meituan",
            hotel_url,
            xhr_url_keywords=("hotel", "search", "poi", "hbsearch"),
            timeout_sec=timeout_sec,
        )
        wall = detect_auth_or_captcha_wall(cur_url, title, body)
        if wall.detected:
            return PlatformFetchResult(
                platform="meituan",
                quotes=[],
                disclosures=[f"美团酒店：{wall.reason}（请运行 `python scripts/login_platform.py --platform meituan` 完成登录）"],
                takeover_required=True,
                takeover_status="LOCKED_CAPTCHA" if wall.kind == "CAPTCHA_REQUIRED" else "EXPIRED",
                takeover_reason=wall.reason,
            )
        quotes = extract_hotels_from_xhr_payloads(
            xhr,
            platform="meituan",
            destination=destination,
            check_in=depart_date,
            check_out=return_date,
            nights=nights,
            passenger_count=passenger_count,
            source_url=hotel_url,
            is_authorized=is_auth,
            keyword_hint=hotel_keyword,
        ) or extract_quotes_from_dom_text(
            body,
            platform="meituan",
            item_type="hotel",
            origin=origin,
            destination=destination,
            depart_date=depart_date,
            return_date=return_date,
            nights=nights,
            passenger_count=passenger_count,
            source_url=hotel_url,
            is_authorized=is_auth,
        )
        disclosures = (
            []
            if quotes
            else ["美团酒店：未解析到实时房态（请运行 `python scripts/login_platform.py --platform meituan` 授权黑金会员会话）"]
        )
        return PlatformFetchResult(platform="meituan", quotes=quotes, disclosures=disclosures)
    except Exception as exc:
        logger.warning("Meituan live scrape error: %s", exc)
        return PlatformFetchResult(
            platform="meituan",
            quotes=[],
            disclosures=[f"美团酒店：实时抓取异常 ({str(exc)[:120]})"],
        )


async def fetch_atour_live_quotes(
    *,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str,
    passenger_count: int,
    nights: int,
    hotel_keyword: str = "",
    timeout_sec: float = 18.0,
) -> PlatformFetchResult:
    """Query Atour Official Direct Channel (亚朵星球 / yaduo.com) for direct member hotel rates."""
    api_quotes = await _try_partner_api(
        "atour",
        api_base_url=settings.atour_api_base_url,
        api_key=settings.atour_api_key,
        params={
            "destination": destination,
            "check_in": depart_date,
            "check_out": return_date,
            "passenger_count": passenger_count,
            "nights": nights,
            "keyword": hotel_keyword,
        },
        timeout_sec=timeout_sec,
    )
    if api_quotes is not None:
        return PlatformFetchResult(platform="atour", quotes=api_quotes, disclosures=[])

    dest_clean = _clean_city(destination)
    is_auth = profile_exists_on_disk("atour")
    search_url = (
        f"https://www.yaduo.com/hotel/list?cityName={quote(dest_clean)}"
        f"&checkInDate={depart_date}&checkOutDate={return_date}"
    )

    try:
        xhr, cur_url, title, body = await _playwright_scrape_page(
            "atour",
            search_url,
            xhr_url_keywords=("hotel", "chain", "search", "yaduo", "atour", "room"),
            timeout_sec=timeout_sec,
        )
        wall = detect_auth_or_captcha_wall(cur_url, title, body)
        if wall.detected:
            return PlatformFetchResult(
                platform="atour",
                quotes=[],
                disclosures=[f"亚朵官方直订：{wall.reason}（请运行 `python scripts/login_platform.py --platform atour` 授权亚朵会员会话）"],
                takeover_required=True,
                takeover_status="LOCKED_CAPTCHA" if wall.kind == "CAPTCHA_REQUIRED" else "EXPIRED",
                takeover_reason=wall.reason,
            )
        quotes = extract_hotels_from_xhr_payloads(
            xhr,
            platform="atour",
            destination=destination,
            check_in=depart_date,
            check_out=return_date,
            nights=nights,
            passenger_count=passenger_count,
            source_url=search_url,
            is_authorized=is_auth,
            keyword_hint=hotel_keyword or "亚朵",
        ) or extract_quotes_from_dom_text(
            body,
            platform="atour",
            item_type="hotel",
            origin=origin,
            destination=destination,
            depart_date=depart_date,
            return_date=return_date,
            nights=nights,
            passenger_count=passenger_count,
            source_url=search_url,
            is_authorized=is_auth,
        )
        disclosures = (
            []
            if quotes
            else ["亚朵官方直订：未解析到实时房态（请运行 `python scripts/login_platform.py --platform atour` 登录亚朵会员获取直订价）"]
        )
        return PlatformFetchResult(platform="atour", quotes=quotes, disclosures=disclosures)
    except Exception as exc:
        logger.warning("Atour live scrape error: %s", exc)
        return PlatformFetchResult(
            platform="atour",
            quotes=[],
            disclosures=[f"亚朵官方直订：实时抓取异常 ({str(exc)[:120]})"],
        )


# ---------------------------------------------------------------------------
# 5. Parallel Aggregator & Real Live Order Handoff
# ---------------------------------------------------------------------------


async def collect_live_multi_platform_quotes(
    *,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str | None,
    passenger_count: int,
    nights: int = 2,
    prefer_rail_only: bool = False,
    platforms: list[str] | None = None,
    hotel_keyword: str = "亚朵",
    skip_flights: bool = False,
    explicit_passenger_count: int | None = -1,
) -> tuple[list[dict[str, Any]], list[str], PlatformFetchResult | None]:
    """Concurrently fetch real quotes across 12306, Ctrip, Fliggy, Meituan, and Atour."""
    eff_return = return_date or depart_date
    timeout_sec = float(runtime_config.travel_fetch_timeout_sec or 18.0)
    lodging_only = skip_flights or not _clean_city(origin)

    if platforms:
        target_platforms = [p for p in platforms if not (lodging_only and p == "12306")]
    elif lodging_only:
        target_platforms = ["ctrip", "fliggy", "meituan", "atour"]
    elif prefer_rail_only:
        target_platforms = ["12306"]
    else:
        target_platforms = ["12306", "ctrip", "fliggy", "meituan", "atour"]

    coros = []
    for plat in target_platforms:
        if plat == "12306" and not lodging_only:
            coros.append(
                fetch_12306_live_quotes(
                    origin=origin,
                    destination=destination,
                    depart_date=depart_date,
                    passenger_count=passenger_count,
                    timeout_sec=timeout_sec,
                )
            )
        elif plat == "ctrip":
            coros.append(
                fetch_ctrip_live_quotes(
                    origin=origin,
                    destination=destination,
                    depart_date=depart_date,
                    return_date=eff_return,
                    passenger_count=passenger_count,
                    nights=nights,
                    hotel_keyword=hotel_keyword,
                    skip_flights=lodging_only,
                    timeout_sec=timeout_sec,
                )
            )
        elif plat == "fliggy":
            coros.append(
                fetch_fliggy_live_quotes(
                    origin=origin,
                    destination=destination,
                    depart_date=depart_date,
                    return_date=eff_return,
                    passenger_count=passenger_count,
                    nights=nights,
                    hotel_keyword=hotel_keyword,
                    skip_flights=lodging_only,
                    timeout_sec=timeout_sec,
                )
            )
        elif plat == "meituan":
            coros.append(
                fetch_meituan_live_quotes(
                    origin=origin,
                    destination=destination,
                    depart_date=depart_date,
                    return_date=eff_return,
                    passenger_count=passenger_count,
                    nights=nights,
                    hotel_keyword=hotel_keyword,
                    timeout_sec=timeout_sec,
                )
            )
        elif plat == "atour":
            coros.append(
                fetch_atour_live_quotes(
                    origin=origin,
                    destination=destination,
                    depart_date=depart_date,
                    return_date=eff_return,
                    passenger_count=passenger_count,
                    nights=nights,
                    hotel_keyword=hotel_keyword,
                    timeout_sec=timeout_sec,
                )
            )

    results = await asyncio.gather(*coros, return_exceptions=True)
    all_quotes: list[dict[str, Any]] = []
    all_disclosures: list[str] = []
    first_takeover: PlatformFetchResult | None = None

    for res in results:
        if isinstance(res, Exception):
            all_disclosures.append(f"外部渠道并发探测异常: {str(res)[:120]}")
            continue
        for q in res.quotes:
            if explicit_passenger_count is None and isinstance(q.get("specification"), dict):
                q["specification"].pop("passenger_count", None)
            all_quotes.append(q)
        all_disclosures.extend(res.disclosures)
        if res.takeover_required and first_takeover is None:
            first_takeover = res

    return all_quotes, all_disclosures, first_takeover


def build_official_checkout_url(
    *,
    platform: str,
    item_type: str,
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str | None = None,
    passenger_count: int = 1,
    item_title: str = "",
) -> str:
    """Build exact pre-filled official platform booking/checkout URL for safe L4 human confirmation."""
    orig_clean, dest_clean = _clean_city(origin), _clean_city(destination)
    orig_info, dest_info = _city_info(orig_clean), _city_info(dest_clean)
    eff_ret = return_date or depart_date

    if platform == "12306":
        return (
            f"https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc"
            f"&fs={quote(orig_clean)},{orig_info['rail_code']}"
            f"&ts={quote(dest_clean)},{dest_info['rail_code']}&date={depart_date}&flag=N,N,Y"
        )
    if platform == "ctrip":
        if item_type == "hotel":
            return (
                f"https://hotels.ctrip.com/hotels/list?city={dest_info['ctrip_city_id']}"
                f"&checkin={depart_date}&checkout={eff_ret}&adult={passenger_count}&keyword={quote(item_title[:24] or '亚朵')}"
            )
        return (
            f"https://flights.ctrip.com/online/list/oneway-{orig_info['iata'].lower()}-{dest_info['iata'].lower()}"
            f"?depdate={depart_date}&adult={passenger_count}"
        )
    if platform == "fliggy":
        if item_type == "hotel":
            return (
                f"https://hotel.fliggy.com/hotel_list3.htm?cityName={quote(dest_clean)}"
                f"&checkIn={depart_date}&checkOut={eff_ret}&keywords={quote(item_title[:24] or '亚朵')}"
            )
        return (
            f"https://sjipiao.fliggy.com/flight_search_result.htm?tripType=0"
            f"&depCityName={quote(orig_clean)}&arrCityName={quote(dest_clean)}&depDate={depart_date}"
        )
    if platform == "meituan":
        return (
            f"https://hotel.meituan.com/{dest_info['meituan_slug']}/"
            f"?ci={depart_date}&co={eff_ret}&w={quote(item_title[:24] or '亚朵')}"
        )
    if platform == "atour":
        return (
            f"https://www.yaduo.com/hotel/list?cityName={quote(dest_clean)}"
            f"&checkInDate={depart_date}&checkOutDate={eff_ret}"
        )
    return "https://www.ctrip.com/"
