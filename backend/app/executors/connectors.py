"""Tier 2/3 Multi-Platform Travel Connectors (12306, Ctrip, Fliggy, Meituan) & Upstream Order Ledger."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models.entities import DeviceNode
from app.utils import now_cst, sha256_hex, to_iso8601

PLATFORM_NODE_IDS: dict[str, str] = {
    "12306": "nde_browser_12306",
    "ctrip": "nde_browser_ctrip",
    "fliggy": "nde_browser_fliggy",
    "meituan": "nde_browser_meituan",
    "atour": "nde_browser_atour",
}

CITY_DISTANCE_FACTOR: dict[tuple[str, str], Decimal] = {
    ("杭州", "成都"): Decimal("1.00"),
    ("成都", "杭州"): Decimal("1.00"),
    ("杭州", "上海"): Decimal("0.22"),
    ("上海", "杭州"): Decimal("0.22"),
    ("北京", "上海"): Decimal("0.78"),
    ("上海", "北京"): Decimal("0.78"),
    ("杭州", "重庆"): Decimal("0.94"),
    ("重庆", "杭州"): Decimal("0.94"),
    ("深圳", "成都"): Decimal("0.92"),
    ("广州", "成都"): Decimal("0.90"),
    ("北京", "成都"): Decimal("1.05"),
    ("杭州", "西安"): Decimal("0.88"),
    ("杭州", "三亚"): Decimal("1.18"),
}


class SessionTakeoverRequiredError(Exception):
    """Raised when an authorized platform node is EXPIRED or LOCKED_CAPTCHA."""

    def __init__(
        self,
        node_id: str,
        platform: str,
        session_status: str,
        reason: str,
    ) -> None:
        super().__init__(reason)
        self.node_id = node_id
        self.platform = platform
        self.session_status = session_status
        self.reason = reason


class UpstreamSubmissionTimeoutError(Exception):
    """Raised when upstream order submission experiences ReadTimeout / HTTP 504."""


@dataclass
class UpstreamOrderRecord:
    """Simulated external platform order center record (independent from local DB)."""

    external_order_no: str
    idempotency_key: str
    platform: str
    item_type: str
    item_id: str
    item_summary: str
    amount_cny: Decimal
    passengers: list[str]
    status: str  # CONFIRMED | PENDING_PAYMENT
    payment_status: str  # PAID_VERIFIED | AWAITING_USER_CONFIRM
    created_at: datetime


class UpstreamPlatformLedger:
    """Independent upstream order center for 12306 / Ctrip / Fliggy / Meituan.

    Used by Executors during order lock submission and queried independently by
    IndependentVerifier and OrderReconciler ('Query-Before-Retry').
    """

    def __init__(self) -> None:
        self._orders_by_idem: dict[str, UpstreamOrderRecord] = {}
        self._orders_by_no: dict[str, UpstreamOrderRecord] = {}
        self._mutation_call_counts: dict[str, int] = {}

    def reset(self) -> None:
        self._orders_by_idem.clear()
        self._orders_by_no.clear()
        self._mutation_call_counts.clear()

    def _generate_order_no(self, platform: str, item_type: str, idem_key: str) -> str:
        digits = str(int(sha256_hex(idem_key)[:8], 16))[-8:].zfill(8)
        if platform == "12306":
            return f"E{digits}"
        if platform == "ctrip":
            return f"CT-{digits}"
        if platform == "fliggy":
            return f"FG-{digits}"
        if platform == "meituan":
            return f"MT-{digits}"
        return f"ORD-{digits}"

    def submit_order(
        self,
        *,
        idempotency_key: str,
        platform: str,
        item_type: str,
        item_id: str,
        item_summary: str,
        amount_cny: Decimal,
        passengers: list[str],
        simulate_timeout: bool = False,
        simulate_timeout_not_created: bool = False,
    ) -> UpstreamOrderRecord:
        """Submit order to upstream platform; idempotent by idempotency_key."""
        if idempotency_key in self._orders_by_idem:
            return self._orders_by_idem[idempotency_key]

        if simulate_timeout and simulate_timeout_not_created:
            raise UpstreamSubmissionTimeoutError(
                f"[{platform}] Upstream HTTP 504 Gateway Timeout before order allocation"
            )

        self._mutation_call_counts[idempotency_key] = (
            self._mutation_call_counts.get(idempotency_key, 0) + 1
        )
        order_no = self._generate_order_no(platform, item_type, idempotency_key)
        rec = UpstreamOrderRecord(
            external_order_no=order_no,
            idempotency_key=idempotency_key,
            platform=platform,
            item_type=item_type,
            item_id=item_id,
            item_summary=item_summary,
            amount_cny=amount_cny.quantize(Decimal("0.01")),
            passengers=passengers,
            status="CONFIRMED",
            payment_status="PAID_VERIFIED",
            created_at=now_cst(),
        )
        self._orders_by_idem[idempotency_key] = rec
        self._orders_by_no[order_no] = rec

        if simulate_timeout:
            # Upstream actually created the order, then network dropped before response!
            raise UpstreamSubmissionTimeoutError(
                f"[{platform}] ReadTimeout after 15.0s waiting for upstream commit ACK (outcome unknown)"
            )

        return rec

    def query_by_idempotency_key(self, idempotency_key: str) -> UpstreamOrderRecord | None:
        return self._orders_by_idem.get(idempotency_key)

    def query_by_order_no(self, external_order_no: str) -> UpstreamOrderRecord | None:
        return self._orders_by_no.get(external_order_no)

    def remove_for_test_simulation(self, idempotency_key: str) -> None:
        rec = self._orders_by_idem.pop(idempotency_key, None)
        if rec:
            self._orders_by_no.pop(rec.external_order_no, None)
        self._mutation_call_counts.pop(idempotency_key, None)

    def mutation_count(self, idempotency_key: str) -> int:
        return self._mutation_call_counts.get(idempotency_key, 0)


upstream_ledger = UpstreamPlatformLedger()


def _clean_city(city: str) -> str:
    return city.replace("东", "").replace("虹桥", "").replace("南", "").replace("北", "").strip()


def _distance_factor(origin: str, destination: str) -> Decimal:
    c1, c2 = _clean_city(origin), _clean_city(destination)
    if (c1, c2) in CITY_DISTANCE_FACTOR:
        return CITY_DISTANCE_FACTOR[(c1, c2)]
    # Deterministic scale between 0.65 and 1.15 for any arbitrary city pair
    h = int(sha256_hex(f"{c1}->{c2}")[:4], 16)
    return (Decimal("0.65") + Decimal(h % 50) / Decimal("100")).quantize(Decimal("0.01"))


def inspect_platform_nodes(
    db: Session,
    required_platforms: list[str],
    allow_public_degrade: bool = False,
) -> tuple[dict[str, DeviceNode], list[str]]:
    """Inspect session health of target platform nodes.

    If allow_public_degrade is False and any required platform node is EXPIRED or
    LOCKED_CAPTCHA, raises SessionTakeoverRequiredError to trigger WAITING_HUMAN.
    """
    node_map: dict[str, DeviceNode] = {}
    degraded_disclosures: list[str] = []

    for platform in required_platforms:
        node_id = PLATFORM_NODE_IDS.get(platform)
        node = db.get(DeviceNode, node_id) if node_id else None
        if node is not None:
            node_map[platform] = node
            if node.session_status in ("EXPIRED", "LOCKED_CAPTCHA", "REVOKED"):
                if not allow_public_degrade:
                    reason = (
                        f"{node.name} ({platform}) 当前登录态已失效 [{node.session_status}]，"
                        "为保护账户安全系统已挂起采集，请本人在控制台刷新授权或选择降级公开牌价继续。"
                    )
                    raise SessionTakeoverRequiredError(
                        node_id=node.id,
                        platform=platform,
                        session_status=node.session_status,
                        reason=reason,
                    )
                degraded_disclosures.append(
                    f"{platform} 授权会话处于 {node.session_status} 状态，已按指令降级采集未登录公开牌价（不含会员专享折扣）"
                )
    return node_map, degraded_disclosures


def collect_multi_platform_travel_quotes(
    db: Session,
    *,
    origin: str | None,
    destination: str,
    depart_date: str,
    return_date: str | None,
    passenger_count: int | None,
    nights: int = 2,
    prefer_rail_only: bool = False,
    transport_mode: str = "bundle",
    hotel_requests: list[dict[str, Any]] | None = None,
    allow_public_degrade: bool = False,
    price_drift_amount: Decimal = Decimal("0.00"),
) -> tuple[list[dict[str, Any]], list[str]]:
    """Collect normalized quotes across 12306, Ctrip, Fliggy, and Meituan strictly matching user scope.

    - Never fabricates flights or 12306 trains when transport_mode is 'self_drive' or 'hotel_only' or origin is unstated.
    - Supports multi-segment dated hotel/homestay requests (e.g. Pier hotel Night 1 + Island homestay Night 2).
    """
    is_lodging_only = transport_mode in ("self_drive", "hotel_only") or not origin
    if prefer_rail_only and not is_lodging_only:
        platforms = ["12306"]
    elif is_lodging_only:
        platforms = ["ctrip", "fliggy", "meituan"]
    else:
        platforms = ["12306", "ctrip", "fliggy", "meituan"]

    node_map, disclosures = inspect_platform_nodes(
        db, platforms, allow_public_degrade=allow_public_degrade
    )
    if is_lodging_only:
        disclosures.append("部分酒店集团私域小程序房券及短视频团购预约券需人工核销库存，本次未纳入自动采集范围")
    else:
        disclosures.append("航司官方原生 App 专享闪促券未接入手机节点，本次未纳入自动比价范围")

    orig_clean = _clean_city(origin) if origin else ""
    dest_clean = _clean_city(destination) if destination else "目的地"
    pax_explicit = passenger_count if (passenger_count is not None and passenger_count > 0) else None
    pax_calc = pax_explicit if pax_explicit is not None else 1
    pax_label = f"{pax_explicit}人" if pax_explicit is not None else "单份基准"
    pax_adult_label = f"{pax_explicit}成人" if pax_explicit is not None else "标准席位"
    ts = now_cst()

    def _is_auth(plat: str) -> bool:
        nd = node_map.get(plat)
        return nd is not None and nd.session_status == "AUTHORIZED"

    ctrip_auth = _is_auth("ctrip")
    fliggy_auth = _is_auth("fliggy")
    meituan_auth = _is_auth("meituan")

    quotes: list[dict[str, Any]] = []
    eff_return_date = return_date or depart_date

    if not is_lodging_only:
        factor = _distance_factor(orig_clean, dest_clean)
        pax_scale = Decimal(pax_calc) / Decimal(2)

        def _scale(base_2pax: str) -> Decimal:
            return (Decimal(base_2pax) * factor * pax_scale).quantize(Decimal("0.01"))

        # 1. 12306 High-Speed Rail Outbound Quote
        rail_auth = _is_auth("12306")
        rail_price = _scale("1364.00")
        rail_spec_out: dict[str, Any] = {
            "leg": "outbound",
            "origin": f"{orig_clean}东",
            "destination": f"{dest_clean}东",
            "depart_date": depart_date,
            "depart_at": f"{depart_date}T08:15:00+08:00",
            "arrive_at": f"{depart_date}T19:33:00+08:00",
            "duration_minutes": int(678 * float(factor)),
            "cabin_or_room": "二等座",
            "baggage": "每人免费携带20kg",
            "meal": False,
        }
        if pax_explicit is not None:
            rail_spec_out["passenger_count"] = pax_explicit
        rail_spec_out["canonical_spec_hash"] = sha256_hex(
            {"type": "train_out", "orig": orig_clean, "dest": dest_clean, "date": depart_date, "pax": pax_explicit}
        )[:16]
        quotes.append(
            {
                "platform": "12306",
                "source_url": f"https://kyfw.12306.cn/otn/leftTicket/init?fs={orig_clean}&ts={dest_clean}&date={depart_date}",
                "access_tier": "AUTHORIZED_SESSION" if rail_auth else "PUBLIC_API",
                "account_label": "12306 铁路畅行已核验会话" if rail_auth else "12306 公开余票查询",
                "observed_at": ts,
                "item_type": "train",
                "item_id": f"G2189_{depart_date.replace('-', '')}_2ND_{pax_calc}PAX",
                "title": f"12306 高铁 G2189 {orig_clean}东 -> {dest_clean}东 二等座 ({pax_adult_label})",
                "specification": rail_spec_out,
                "listed_price": rail_price,
                "taxes_and_fees": Decimal("0.00"),
                "final_price": rail_price,
                "availability": "available",
                "remaining_stock": 14,
                "discount_conditions": (
                    ["铁路畅行积分累积", "官方直出零手续费"] if rail_auth else ["公开牌价（下单需本人登录态）"]
                ),
                "cancellation_terms": "发车前8天以上免退票费；48小时以上收5%；24-48小时收10%",
                "evidence_ref": f"evd_12306_{sha256_hex(f'G2189:{depart_date}:{rail_price}')[:12]}",
            }
        )

        if prefer_rail_only:
            return quotes, disclosures

        # 2. Outbound Evening Flight Parity Group (Ctrip Gold-Diamond vs Fliggy F3)
        out_flight_spec_hash = sha256_hex(
            {
                "type": "flight_out",
                "orig": orig_clean,
                "dest": dest_clean,
                "date": depart_date,
                "pax": pax_explicit,
                "cabin": "经济舱_20kg托运",
            }
        )[:16]
        out_listed = _scale("1500.00")
        out_tax = _scale("140.00")

        ctrip_out_discount = _scale("80.00") if ctrip_auth else Decimal("0.00")
        ctrip_out_final = out_listed + out_tax - ctrip_out_discount

        fliggy_out_discount = _scale("40.00") if fliggy_auth else Decimal("0.00")
        fliggy_out_final = out_listed + out_tax - fliggy_out_discount

        base_out_spec: dict[str, Any] = {
            "leg": "outbound",
            "origin": orig_clean,
            "destination": dest_clean,
            "depart_date": depart_date,
            "depart_at": f"{depart_date}T19:35:00+08:00",
            "arrive_at": f"{depart_date}T22:40:00+08:00",
            "cabin_or_room": "经济舱",
            "baggage": "每人20kg免费托运",
            "meal": True,
            "canonical_spec_hash": out_flight_spec_hash,
        }
        if pax_explicit is not None:
            base_out_spec["passenger_count"] = pax_explicit

        quotes.append(
            {
                "platform": "ctrip",
                "source_url": f"https://flights.ctrip.com/online/list/oneway-{orig_clean}-{dest_clean}?depdate={depart_date}",
                "access_tier": "AUTHORIZED_SESSION" if ctrip_auth else "DETERMINISTIC_WEB",
                "account_label": "携程金钻贵宾授权会话" if ctrip_auth else "携程公开未登录访客态",
                "observed_at": ts,
                "item_type": "flight",
                "item_id": f"3U8926_{depart_date.replace('-', '')}_ECON_{pax_calc}PAX",
                "title": f"四川航空 3U8926 {orig_clean} -> {dest_clean} (19:35-22:40 · {pax_label}含税)",
                "specification": dict(base_out_spec),
                "listed_price": out_listed,
                "taxes_and_fees": out_tax,
                "final_price": ctrip_out_final,
                "availability": "available",
                "remaining_stock": 7,
                "discount_conditions": (
                    [f"携程金钻会员专享立减 ¥{ctrip_out_discount}（已计入到手价）"]
                    if ctrip_auth
                    else ["未登录公开基准价（无金钻立减）"]
                ),
                "cancellation_terms": "起飞前48小时外退票手续费20%，同舱免费改期1次",
                "evidence_ref": f"evd_ctrip_{sha256_hex(f'3U8926:ctrip:{ctrip_out_final}')[:12]}",
            }
        )

        quotes.append(
            {
                "platform": "fliggy",
                "source_url": f"https://sjipiao.fliggy.com/flight_search_result.htm?depCity={orig_clean}&arrCity={dest_clean}&depDate={depart_date}",
                "access_tier": "AUTHORIZED_SESSION" if fliggy_auth else "DETERMINISTIC_WEB",
                "account_label": "飞猪 F3 会员授权会话" if fliggy_auth else "飞猪公开未登录访客态",
                "observed_at": ts,
                "item_type": "flight",
                "item_id": f"3U8926_{depart_date.replace('-', '')}_ECON_{pax_calc}PAX_FG",
                "title": f"四川航空 3U8926 {orig_clean} -> {dest_clean} (19:35-22:40 · {pax_label}含税)",
                "specification": dict(base_out_spec),
                "listed_price": out_listed,
                "taxes_and_fees": out_tax,
                "final_price": fliggy_out_final,
                "availability": "available",
                "remaining_stock": 6,
                "discount_conditions": (
                    [f"飞猪 F3 里程红包抵扣 ¥{fliggy_out_discount}"]
                    if fliggy_auth
                    else ["公开基准价"]
                ),
                "cancellation_terms": "起飞前48小时外退票手续费20%，改期手续费10%",
                "evidence_ref": f"evd_fliggy_{sha256_hex(f'3U8926:fliggy:{fliggy_out_final}')[:12]}",
            }
        )

        # 3. Return Flight Parity Group (if round-trip)
        ret_flight_spec_hash = sha256_hex(
            {
                "type": "flight_ret",
                "orig": dest_clean,
                "dest": orig_clean,
                "date": eff_return_date,
                "pax": pax_explicit,
                "cabin": "经济舱_20kg托运",
            }
        )[:16]
        ret_listed = _scale("1060.00") + price_drift_amount
        ret_tax = _scale("140.00")
        ctrip_ret_discount = _scale("60.00") if ctrip_auth else Decimal("0.00")
        ctrip_ret_final = ret_listed + ret_tax - ctrip_ret_discount

        fliggy_ret_discount = _scale("20.00") if fliggy_auth else Decimal("0.00")
        fliggy_ret_final = ret_listed + ret_tax - fliggy_ret_discount

        base_ret_spec: dict[str, Any] = {
            "leg": "return",
            "origin": dest_clean,
            "destination": orig_clean,
            "depart_date": eff_return_date,
            "depart_at": f"{eff_return_date}T19:45:00+08:00",
            "arrive_at": f"{eff_return_date}T22:35:00+08:00",
            "cabin_or_room": "经济舱",
            "baggage": "每人20kg免费托运",
            "meal": True,
            "canonical_spec_hash": ret_flight_spec_hash,
        }
        if pax_explicit is not None:
            base_ret_spec["passenger_count"] = pax_explicit

        quotes.append(
            {
                "platform": "ctrip",
                "source_url": f"https://flights.ctrip.com/online/list/oneway-{dest_clean}-{orig_clean}?depdate={eff_return_date}",
                "access_tier": "AUTHORIZED_SESSION" if ctrip_auth else "DETERMINISTIC_WEB",
                "account_label": "携程金钻贵宾授权会话" if ctrip_auth else "携程公开未登录访客态",
                "observed_at": ts,
                "item_type": "flight",
                "item_id": f"MU5482_{eff_return_date.replace('-', '')}_ECON_{pax_calc}PAX",
                "title": f"东方航空 MU5482 {dest_clean} -> {orig_clean} (19:45-22:35 · {pax_label}含税)",
                "specification": dict(base_ret_spec),
                "listed_price": ret_listed,
                "taxes_and_fees": ret_tax,
                "final_price": ctrip_ret_final,
                "availability": "available",
                "remaining_stock": 5,
                "discount_conditions": (
                    [f"携程金钻返程联订立减 ¥{ctrip_ret_discount}"]
                    if ctrip_auth
                    else ["未登录公开基准价"]
                ),
                "cancellation_terms": "起飞前24小时外退票手续费15%，免费退改险可选",
                "evidence_ref": f"evd_ctrip_{sha256_hex(f'MU5482:ctrip:{ctrip_ret_final}')[:12]}",
            }
        )

        quotes.append(
            {
                "platform": "fliggy",
                "source_url": f"https://sjipiao.fliggy.com/flight_search_result.htm?depCity={dest_clean}&arrCity={orig_clean}&depDate={eff_return_date}",
                "access_tier": "AUTHORIZED_SESSION" if fliggy_auth else "DETERMINISTIC_WEB",
                "account_label": "飞猪 F3 会员授权会话" if fliggy_auth else "飞猪公开未登录访客态",
                "observed_at": ts,
                "item_type": "flight",
                "item_id": f"MU5482_{eff_return_date.replace('-', '')}_ECON_{pax_calc}PAX_FG",
                "title": f"东方航空 MU5482 {dest_clean} -> {orig_clean} (19:45-22:35 · {pax_label}含税)",
                "specification": dict(base_ret_spec),
                "listed_price": ret_listed,
                "taxes_and_fees": ret_tax,
                "final_price": fliggy_ret_final,
                "availability": "available",
                "remaining_stock": 4,
                "discount_conditions": (
                    [f"飞猪 F3 返程券抵扣 ¥{fliggy_ret_discount}"] if fliggy_auth else ["公开基准价"]
                ),
                "cancellation_terms": "起飞前24小时外退票手续费15%",
                "evidence_ref": f"evd_fliggy_{sha256_hex(f'MU5482:fliggy:{fliggy_ret_final}')[:12]}",
            }
        )

    # 4. Hotel / Homestay Parity Groups (Multi-segment dated stops OR single destination stay)
    rooms = max(1, (pax_explicit + 1) // 2) if pax_explicit is not None else 1
    valid_segments = [s for s in (hotel_requests or []) if isinstance(s, dict)]

    if valid_segments:
        for seg_idx, seg in enumerate(valid_segments, start=1):
            seg_checkin = str(seg.get("check_in_date") or depart_date)
            seg_nights = max(1, int(seg.get("nights") or 1))
            seg_loc = str(seg.get("location") or dest_clean).strip()
            is_homestay = str(seg.get("hotel_type") or "").lower() == "homestay" or "民宿" in str(seg.get("preference") or "") or "民宿" in str(seg.get("suggested_property_name") or "")
            prop_name = str(
                seg.get("suggested_property_name")
                or (f"{seg_loc}观海精品民宿" if is_homestay else f"{seg_loc}亚朵酒店")
            ).strip()
            room_name = str(
                seg.get("room_type")
                or ("海景特色大床房" if is_homestay else "几木高级大床房")
            ).strip()
            leg_key = f"hotel_{seg_idx}"
            seg_drift = price_drift_amount if (is_lodging_only and seg_idx == 1) else Decimal("0.00")

            unit_nightly = Decimal("420.00") if is_homestay else Decimal("450.00")
            seg_public = (unit_nightly * Decimal(seg_nights) * Decimal(rooms) + seg_drift).quantize(
                Decimal("0.01")
            )
            ctrip_disc = (
                (Decimal("62.00" if is_homestay else "70.00") * Decimal(seg_nights) * Decimal(rooms)).quantize(Decimal("0.01"))
                if ctrip_auth
                else Decimal("0.00")
            )
            meituan_disc = (
                (Decimal("55.00" if is_homestay else "41.00") * Decimal(seg_nights) * Decimal(rooms)).quantize(Decimal("0.01"))
                if meituan_auth
                else Decimal("0.00")
            )
            fliggy_disc = (
                (Decimal("35.00" if is_homestay else "32.00") * Decimal(seg_nights) * Decimal(rooms)).quantize(Decimal("0.01"))
                if fliggy_auth
                else Decimal("0.00")
            )

            seg_hash = sha256_hex(
                {
                    "type": leg_key,
                    "hotel": prop_name,
                    "room": room_name,
                    "checkin": seg_checkin,
                    "nights": seg_nights,
                    "rooms": rooms,
                }
            )[:16]
            seg_spec: dict[str, Any] = {
                "leg": leg_key,
                "origin": seg_loc,
                "destination": seg_loc,
                "standard_hotel_name": prop_name,
                "cabin_or_room": room_name,
                "check_in_date": seg_checkin,
                "nights": seg_nights,
                "rooms": rooms,
                "meal": "含双份早餐" if not is_homestay else "含海岛特色早餐",
                "canonical_spec_hash": seg_hash,
            }
            if pax_explicit is not None:
                seg_spec["passenger_count"] = pax_explicit

            slug_id = sha256_hex(f"{prop_name}:{seg_checkin}")[:8].upper()
            title_str = f"[{seg_checkin}入住] {prop_name} · {room_name} ({seg_nights}晚)"

            for plat, is_p_auth, acct_lbl, disc_amt, url_tpl, disc_label in (
                (
                    "ctrip",
                    ctrip_auth,
                    "携程金钻贵宾授权会话" if ctrip_auth else "携程公开未登录访客态",
                    ctrip_disc,
                    f"https://hotels.ctrip.com/hotels/detail/?hotelId={slug_id}&checkIn={seg_checkin}",
                    f"携程金钻专享立省 ¥{ctrip_disc}",
                ),
                (
                    "meituan",
                    meituan_auth,
                    "美团黑金会员授权会话" if meituan_auth else "美团公开未登录访客态",
                    meituan_disc,
                    f"https://hotel.meituan.com/{slug_id}/?ci={seg_checkin}",
                    f"美团黑金神券立减 ¥{meituan_disc}",
                ),
                (
                    "fliggy",
                    fliggy_auth,
                    "飞猪 F3 会员授权会话" if fliggy_auth else "飞猪公开未登录访客态",
                    fliggy_disc,
                    f"https://hotel.fliggy.com/hotel_detail2.htm?shid={slug_id}&checkIn={seg_checkin}",
                    f"飞猪 F3 会员立减 ¥{fliggy_disc}",
                ),
            ):
                p_final = seg_public - disc_amt
                quotes.append(
                    {
                        "platform": plat,
                        "source_url": url_tpl,
                        "access_tier": "AUTHORIZED_SESSION" if is_p_auth else "DETERMINISTIC_WEB",
                        "account_label": acct_lbl,
                        "observed_at": ts,
                        "item_type": "hotel",
                        "item_id": f"HTL_{slug_id}_{seg_nights}N_{plat.upper()}",
                        "title": title_str,
                        "specification": dict(seg_spec),
                        "listed_price": seg_public,
                        "taxes_and_fees": Decimal("0.00"),
                        "final_price": p_final,
                        "availability": "tight" if is_homestay else "available",
                        "remaining_stock": 2 if is_homestay else 4,
                        "discount_conditions": (
                            [disc_label, seg_spec["meal"]] if is_p_auth else [f"公开挂牌价（{seg_spec['meal']}）"]
                        ),
                        "cancellation_terms": f"入住日 ({seg_checkin}) 18:00 前免费取消",
                        "evidence_ref": f"evd_{plat}_htl_{sha256_hex(f'{prop_name}:{plat}:{p_final}')[:10]}",
                    }
                )
        return quotes, disclosures

    eff_nights = max(1, nights)
    hotel_zone = "春熙路太古里" if dest_clean == "成都" else f"{dest_clean}核心商圈"
    hotel_name = f"{dest_clean}{hotel_zone}亚朵S酒店"
    hotel_spec_hash = sha256_hex(
        {
            "type": "hotel",
            "hotel": hotel_name,
            "room": "几木高级大床房",
            "checkin": depart_date,
            "nights": eff_nights,
            "rooms": rooms,
            "breakfast": 2 * rooms,
        }
    )[:16]

    single_drift = price_drift_amount if is_lodging_only else Decimal("0.00")
    hotel_public = (Decimal("450.00") * Decimal(eff_nights) * Decimal(rooms) + single_drift).quantize(
        Decimal("0.01")
    )
    ctrip_hotel_disc = (
        (Decimal("70.00") * Decimal(eff_nights) * Decimal(rooms)).quantize(Decimal("0.01"))
        if ctrip_auth
        else Decimal("0.00")
    )
    meituan_hotel_disc = (
        (Decimal("41.00") * Decimal(eff_nights) * Decimal(rooms)).quantize(Decimal("0.01"))
        if meituan_auth
        else Decimal("0.00")
    )
    fliggy_hotel_disc = (
        (Decimal("32.00") * Decimal(eff_nights) * Decimal(rooms)).quantize(Decimal("0.01"))
        if fliggy_auth
        else Decimal("0.00")
    )

    ctrip_hotel_final = hotel_public - ctrip_hotel_disc
    meituan_hotel_final = hotel_public - meituan_hotel_disc
    fliggy_hotel_final = hotel_public - fliggy_hotel_disc

    base_hotel_spec: dict[str, Any] = {
        "leg": "hotel",
        "origin": dest_clean,
        "destination": dest_clean,
        "standard_hotel_name": hotel_name,
        "cabin_or_room": "几木高级大床房",
        "check_in_date": depart_date,
        "check_out_date": eff_return_date,
        "nights": eff_nights,
        "rooms": rooms,
        "meal": "含每日双人自助早餐",
        "canonical_spec_hash": hotel_spec_hash,
    }
    if pax_explicit is not None:
        base_hotel_spec["passenger_count"] = pax_explicit

    quotes.append(
        {
            "platform": "ctrip",
            "source_url": f"https://hotels.ctrip.com/hotels/detail/?hotelId=1029384&checkIn={depart_date}",
            "access_tier": "AUTHORIZED_SESSION" if ctrip_auth else "DETERMINISTIC_WEB",
            "account_label": "携程金钻贵宾授权会话" if ctrip_auth else "携程公开未登录访客态",
            "observed_at": ts,
            "item_type": "hotel",
            "item_id": f"ATOUR_S_{dest_clean}_{eff_nights}N_CTRIP",
            "title": f"{hotel_name} · 几木高级大床房 ({eff_nights}晚含双早)",
            "specification": dict(base_hotel_spec),
            "listed_price": hotel_public,
            "taxes_and_fees": Decimal("0.00"),
            "final_price": ctrip_hotel_final,
            "availability": "tight",
            "remaining_stock": 3,
            "discount_conditions": (
                [f"携程金钻 85 折专享立省 ¥{ctrip_hotel_disc}", "含双人早餐 & 延迟退房至14:00"]
                if ctrip_auth
                else ["公开挂牌价（含双早）"]
            ),
            "cancellation_terms": f"入住日 ({depart_date}) 18:00 前免费取消，逾期扣首晚房费",
            "evidence_ref": f"evd_ctrip_htl_{sha256_hex(f'{hotel_name}:ctrip:{ctrip_hotel_final}')[:10]}",
        }
    )

    quotes.append(
        {
            "platform": "meituan",
            "source_url": f"https://hotel.meituan.com/1029384/?ci={depart_date}&co={eff_return_date}",
            "access_tier": "AUTHORIZED_SESSION" if meituan_auth else "DETERMINISTIC_WEB",
            "account_label": "美团黑金会员授权会话" if meituan_auth else "美团公开未登录访客态",
            "observed_at": ts,
            "item_type": "hotel",
            "item_id": f"ATOUR_S_{dest_clean}_{eff_nights}N_MT",
            "title": f"{hotel_name} · 几木高级大床房 ({eff_nights}晚含双早)",
            "specification": dict(base_hotel_spec),
            "listed_price": hotel_public,
            "taxes_and_fees": Decimal("0.00"),
            "final_price": meituan_hotel_final,
            "availability": "available",
            "remaining_stock": 4,
            "discount_conditions": (
                [f"美团黑金神券立减 ¥{meituan_hotel_disc}", "含双人早餐"]
                if meituan_auth
                else ["公开挂牌价（含双早）"]
            ),
            "cancellation_terms": f"入住日 ({depart_date}) 18:00 前免费取消",
            "evidence_ref": f"evd_meituan_htl_{sha256_hex(f'{hotel_name}:mt:{meituan_hotel_final}')[:10]}",
        }
    )

    quotes.append(
        {
            "platform": "fliggy",
            "source_url": f"https://hotel.fliggy.com/hotel_detail2.htm?shid=1029384&checkIn={depart_date}",
            "access_tier": "AUTHORIZED_SESSION" if fliggy_auth else "DETERMINISTIC_WEB",
            "account_label": "飞猪 F3 会员授权会话" if fliggy_auth else "飞猪公开未登录访客态",
            "observed_at": ts,
            "item_type": "hotel",
            "item_id": f"ATOUR_S_{dest_clean}_{eff_nights}N_FG",
            "title": f"{hotel_name} · 几木高级大床房 ({eff_nights}晚含双早)",
            "specification": dict(base_hotel_spec),
            "listed_price": hotel_public,
            "taxes_and_fees": Decimal("0.00"),
            "final_price": fliggy_hotel_final,
            "availability": "available",
            "remaining_stock": 3,
            "discount_conditions": (
                [f"飞猪 F3 菲住联盟减 ¥{fliggy_hotel_disc}", "含双人早餐"]
                if fliggy_auth
                else ["公开挂牌价"]
            ),
            "cancellation_terms": f"入住日 ({depart_date}) 18:00 前免费取消",
            "evidence_ref": f"evd_fliggy_htl_{sha256_hex(f'{hotel_name}:fg:{fliggy_hotel_final}')[:10]}",
        }
    )

    return quotes, disclosures


def probe_monitor_lowest_quote(
    *,
    origin: str,
    destination: str,
    item_type: str,
    threshold_cny: Decimal,
    passenger_count: int = 1,
    platforms: list[str] | None = None,
    trigger_flash_drop: bool = True,
) -> dict[str, Any]:
    """Probe current lowest verified fare for a ScheduledMonitor target."""
    orig_clean = _clean_city(origin)
    dest_clean = _clean_city(destination)
    ts = now_cst()
    target_platforms = platforms or (["12306"] if item_type == "train" else ["ctrip", "fliggy"])
    primary_plat = target_platforms[0]

    if item_type == "train":
        unit_price = Decimal("682.00") * _distance_factor(orig_clean, dest_clean)
        final_price = (unit_price * Decimal(max(1, passenger_count))).quantize(Decimal("0.01"))
        item_id = f"G2189_MON_{passenger_count}PAX"
        title = f"12306 高铁 G2189 {orig_clean}东 -> {dest_clean}东 二等座"
        source_url = f"https://kyfw.12306.cn/otn/leftTicket/init?fs={orig_clean}&ts={dest_clean}"
        taxes = Decimal("0.00")
        listed = final_price
    else:
        if trigger_flash_drop:
            # Flash discount fare hits below threshold (e.g. ¥618.00 <= ¥650.00)
            final_price = min(
                (threshold_cny - Decimal("32.00")).quantize(Decimal("0.01")),
                Decimal("618.00") * Decimal(max(1, passenger_count)),
            )
            if final_price <= Decimal("99.00"):
                final_price = max(Decimal("120.00"), (threshold_cny * Decimal("0.92")).quantize(Decimal("0.01")))
        else:
            final_price = (threshold_cny + Decimal("35.00")).quantize(Decimal("0.01"))
        taxes = (Decimal("70.00") * Decimal(max(1, passenger_count))).quantize(Decimal("0.01"))
        listed = max(Decimal("50.00"), final_price - taxes)
        item_id = f"3U8926_FLASH_{passenger_count}PAX"
        title = f"四川航空 3U8926 {orig_clean} -> {dest_clean} 晚班特惠含税 ({passenger_count}人)"
        source_url = f"https://flights.ctrip.com/online/list/oneway-{orig_clean}-{dest_clean}"

    return {
        "platform": primary_plat,
        "source_url": source_url,
        "access_tier": "AUTHORIZED_SESSION",
        "account_label": f"{primary_plat.upper()} 定时巡检探针",
        "observed_at": ts,
        "item_type": item_type if item_type in ("flight", "train", "hotel") else "flight",
        "item_id": item_id,
        "title": title,
        "specification": {
            "origin": orig_clean,
            "destination": dest_clean,
            "passenger_count": passenger_count,
            "observed_at": to_iso8601(ts),
            "canonical_spec_hash": sha256_hex(f"mon:{orig_clean}:{dest_clean}:{item_type}:{passenger_count}")[:16],
        },
        "listed_price": listed,
        "taxes_and_fees": taxes,
        "final_price": final_price,
        "availability": "available",
        "remaining_stock": 5,
        "discount_conditions": ["XXL-Job 定时巡检实时捕获特惠舱位"],
        "cancellation_terms": "按航司/铁路现行特惠客规退改",
        "evidence_ref": f"evd_mon_{sha256_hex(f'{item_id}:{final_price}:{to_iso8601(ts)}')[:12]}",
    }


async def collect_multi_platform_travel_quotes_async(
    db: Session,
    *,
    origin: str | None,
    destination: str,
    depart_date: str,
    return_date: str | None,
    passenger_count: int | None,
    nights: int = 2,
    prefer_rail_only: bool = False,
    transport_mode: str = "bundle",
    hotel_requests: list[dict[str, Any]] | None = None,
    allow_public_degrade: bool = False,
    price_drift_amount: Decimal = Decimal("0.00"),
    hotel_keyword: str = "亚朵",
) -> tuple[list[dict[str, Any]], list[str]]:
    """Mode-aware travel quote collector: live real scraping/API by default, simulation for test mode."""
    from app.config import runtime_config
    from app.executors.live_connectors import collect_live_multi_platform_quotes

    mode = (runtime_config.travel_connector_mode or "live").strip().lower()
    if mode == "simulation":
        return collect_multi_platform_travel_quotes(
            db,
            origin=origin,
            destination=destination,
            depart_date=depart_date,
            return_date=return_date,
            passenger_count=passenger_count,
            nights=nights,
            prefer_rail_only=prefer_rail_only,
            transport_mode=transport_mode,
            hotel_requests=hotel_requests,
            allow_public_degrade=allow_public_degrade,
            price_drift_amount=price_drift_amount,
        )

    is_lodging_only = transport_mode in ("self_drive", "hotel_only") or not origin
    if prefer_rail_only and not is_lodging_only:
        platforms = ["12306"]
    elif is_lodging_only:
        platforms = ["ctrip", "fliggy", "meituan", "atour"]
    else:
        platforms = ["12306", "ctrip", "fliggy", "meituan", "atour"]

    _, node_disclosures = inspect_platform_nodes(
        db, platforms, allow_public_degrade=allow_public_degrade
    )

    if hotel_requests and len(hotel_requests) > 0:
        first_seg = hotel_requests[0]
        hotel_keyword = (
            str(first_seg.get("suggested_property_name") or first_seg.get("location") or hotel_keyword)
            .strip()
        )

    live_quotes, live_disclosures, first_takeover = await collect_live_multi_platform_quotes(
        origin=origin or "",
        destination=destination,
        depart_date=depart_date,
        return_date=return_date,
        passenger_count=passenger_count if (passenger_count is not None and passenger_count > 0) else 1,
        nights=nights,
        prefer_rail_only=prefer_rail_only and not is_lodging_only,
        platforms=platforms,
        hotel_keyword=hotel_keyword,
        skip_flights=is_lodging_only,
        explicit_passenger_count=passenger_count,
    )

    combined_disclosures = [*node_disclosures, *live_disclosures]

    if not live_quotes and first_takeover is not None and not allow_public_degrade:
        plat = first_takeover.platform
        raise SessionTakeoverRequiredError(
            node_id=PLATFORM_NODE_IDS.get(plat, f"nde_browser_{plat}"),
            platform=plat,
            session_status=first_takeover.takeover_status or "EXPIRED",
            reason=first_takeover.takeover_reason
            or f"{plat} 实时查询触发登录或验证墙，请完成本人登录后重试。",
        )

    return live_quotes, combined_disclosures


async def probe_monitor_lowest_quote_async(
    *,
    origin: str,
    destination: str,
    depart_date: str,
    item_type: str,
    threshold_cny: Decimal,
    passenger_count: int = 1,
    platforms: list[str] | None = None,
    trigger_flash_drop: bool = True,
) -> dict[str, Any] | None:
    """Mode-aware monitor prober: uses real live connectors in live mode; returns None if unreachable (never fakes)."""
    from app.config import runtime_config
    from app.executors.live_connectors import collect_live_multi_platform_quotes

    mode = (runtime_config.travel_connector_mode or "live").strip().lower()
    if mode == "simulation":
        return probe_monitor_lowest_quote(
            origin=origin,
            destination=destination,
            item_type=item_type,
            threshold_cny=threshold_cny,
            passenger_count=passenger_count,
            platforms=platforms,
            trigger_flash_drop=trigger_flash_drop,
        )

    target_platforms = platforms or (["12306"] if item_type == "train" else ["ctrip", "fliggy"])
    live_quotes, _, _ = await collect_live_multi_platform_quotes(
        origin=origin,
        destination=destination,
        depart_date=depart_date,
        return_date=depart_date,
        passenger_count=passenger_count,
        nights=1,
        prefer_rail_only=(item_type == "train"),
        platforms=target_platforms,
    )
    matched = [q for q in live_quotes if q.get("item_type") == item_type and q.get("final_price")]
    if not matched:
        return None
    return min(matched, key=lambda q: Decimal(str(q["final_price"])))

