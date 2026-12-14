"""Official Enterprise WeChat (WeCom / 企业微信自建应用) Crypto, Callback & Push Client.

Supports:
- Official WeCom AES-256-CBC (PKCS#7 32-byte block) & SHA-1 callback signature verification
- GET /wecom/callback URL verification (echostr decryption)
- POST /wecom/callback encrypted XML decryption (Text / Event / Voice recognition)
- Cached access_token retrieval (memory + Redis)
- Outbound message push (text & textcard, natively rendered inside personal WeChat via WeCom plugin)
- Strict sender allowlist enforcement (WECOM_ALLOWED_USERS)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import struct
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.infra.redis_store import redis_store

logger = logging.getLogger("runa.wecom")

WECOM_API_BASE = "https://qyapi.weixin.qq.com/cgi-bin"
_PKCS7_BLOCK_SIZE = 32


class WeComCryptoError(ValueError):
    """Raised when WeCom callback signature verification or AES decryption fails."""


@dataclass
class WeComInboundMessage:
    """Decrypted inbound WeCom XML message."""

    to_user_name: str
    from_user_name: str
    create_time: int
    msg_type: str
    content: str
    msg_id: str
    agent_id: str
    event: str | None = None
    event_key: str | None = None
    raw_fields: dict[str, str] | None = None


class WeComCrypto:
    """Official WeCom WXBizMsgCrypt implementation (AES-256-CBC + SHA-1)."""

    def __init__(self, *, token: str, encoding_aes_key: str, corp_id: str) -> None:
        self.token = token.strip()
        self.corp_id = corp_id.strip()
        aes_b64 = encoding_aes_key.strip()
        if len(aes_b64) != 43:
            raise WeComCryptoError(
                f"WECOM_ENCODING_AES_KEY 必须为 43 位字符（当前 {len(aes_b64)} 位）"
            )
        try:
            self.aes_key = base64.b64decode(aes_b64 + "=")
        except Exception as exc:
            raise WeComCryptoError(f"WECOM_ENCODING_AES_KEY Base64 解码失败: {exc}") from exc
        if len(self.aes_key) != 32:
            raise WeComCryptoError("WECOM_ENCODING_AES_KEY 解码后必须为 32 字节 AES-256 密钥")
        self.iv = self.aes_key[:16]

    def compute_signature(self, timestamp: str, nonce: str, msg_encrypt: str) -> str:
        items = sorted([self.token, str(timestamp), str(nonce), str(msg_encrypt)])
        return hashlib.sha1("".join(items).encode("utf-8")).hexdigest()

    def verify_signature(
        self, msg_signature: str, timestamp: str, nonce: str, msg_encrypt: str
    ) -> bool:
        expected = self.compute_signature(timestamp, nonce, msg_encrypt)
        return hmac.compare_digest(expected, (msg_signature or "").strip().lower())

    def encrypt(self, plaintext: str, *, timestamp: str | None = None, nonce: str | None = None) -> tuple[str, str]:
        """Encrypt plaintext string -> (msg_encrypt_b64, msg_signature)."""
        ts = timestamp or str(int(time.time()))
        nc = nonce or base64.urlsafe_b64encode(os.urandom(8)).decode("ascii").rstrip("=")

        msg_bytes = plaintext.encode("utf-8")
        corp_bytes = self.corp_id.encode("utf-8")
        raw = os.urandom(16) + struct.pack("!I", len(msg_bytes)) + msg_bytes + corp_bytes

        pad_len = _PKCS7_BLOCK_SIZE - (len(raw) % _PKCS7_BLOCK_SIZE)
        if pad_len == 0:
            pad_len = _PKCS7_BLOCK_SIZE
        padded = raw + bytes([pad_len] * pad_len)

        cipher = Cipher(algorithms.AES(self.aes_key), modes.CBC(self.iv))
        encryptor = cipher.encryptor()
        encrypted = encryptor.update(padded) + encryptor.finalize()
        encrypted_b64 = base64.b64encode(encrypted).decode("ascii")
        sig = self.compute_signature(ts, nc, encrypted_b64)
        return encrypted_b64, sig

    def decrypt(self, msg_signature: str, timestamp: str, nonce: str, msg_encrypt: str) -> str:
        """Verify signature, AES-256-CBC decrypt, strip PKCS#7 padding and verify CorpID."""
        if not self.verify_signature(msg_signature, timestamp, nonce, msg_encrypt):
            raise WeComCryptoError("企业微信回调签名校验失败 (msg_signature mismatch)")

        try:
            ciphertext = base64.b64decode(msg_encrypt)
        except Exception as exc:
            raise WeComCryptoError(f"企业微信密文 Base64 解码失败: {exc}") from exc

        if len(ciphertext) == 0 or len(ciphertext) % 16 != 0:
            raise WeComCryptoError("企业微信密文长度非法")

        cipher = Cipher(algorithms.AES(self.aes_key), modes.CBC(self.iv))
        decryptor = cipher.decryptor()
        padded = decryptor.update(ciphertext) + decryptor.finalize()

        pad_len = padded[-1]
        if pad_len < 1 or pad_len > _PKCS7_BLOCK_SIZE or pad_len > len(padded):
            raise WeComCryptoError("企业微信密文 PKCS#7 填充非法")
        if any(b != pad_len for b in padded[-pad_len:]):
            raise WeComCryptoError("企业微信密文填充校验失败")

        content = padded[:-pad_len]
        if len(content) < 20:
            raise WeComCryptoError("企业微信明文报文过短")

        msg_len = struct.unpack("!I", content[16:20])[0]
        if 20 + msg_len > len(content):
            raise WeComCryptoError("企业微信明文长度越界")

        plaintext = content[20 : 20 + msg_len].decode("utf-8")
        receive_id = content[20 + msg_len :].decode("utf-8")
        if not hmac.compare_digest(receive_id, self.corp_id):
            raise WeComCryptoError("企业微信 CorpID 校验不匹配")
        return plaintext

    def decrypt_xml_envelope(
        self, msg_signature: str, timestamp: str, nonce: str, raw_xml: str
    ) -> WeComInboundMessage:
        """Parse outer WeCom encrypted XML envelope and decrypt inner message XML."""
        try:
            outer_root = ET.fromstring(raw_xml)
        except ET.ParseError as exc:
            raise WeComCryptoError(f"企业微信外层 XML 解析失败: {exc}") from exc

        encrypt_node = outer_root.find("Encrypt")
        if encrypt_node is None or not (encrypt_node.text or "").strip():
            raise WeComCryptoError("企业微信回调 XML 缺少 <Encrypt> 节点")

        inner_xml = self.decrypt(
            msg_signature=msg_signature,
            timestamp=timestamp,
            nonce=nonce,
            msg_encrypt=encrypt_node.text.strip(),
        )
        try:
            inner_root = ET.fromstring(inner_xml)
        except ET.ParseError as exc:
            raise WeComCryptoError(f"企业微信解密后内层 XML 解析失败: {exc}") from exc

        fields: dict[str, str] = {}
        for child in inner_root:
            fields[child.tag] = (child.text or "").strip()

        msg_type = fields.get("MsgType", "text").lower()
        content = fields.get("Content", "")
        # Support WeChat voice-to-text recognition if enabled in WeCom
        if not content and msg_type == "voice" and fields.get("Recognition"):
            content = fields["Recognition"]

        msg_id = fields.get("MsgId") or (
            f"wecom_evt_{fields.get('FromUserName', 'u')}_{fields.get('CreateTime', int(time.time()))}"
        )
        return WeComInboundMessage(
            to_user_name=fields.get("ToUserName", ""),
            from_user_name=fields.get("FromUserName", ""),
            create_time=int(fields.get("CreateTime", "0") or "0"),
            msg_type=msg_type,
            content=content,
            msg_id=msg_id,
            agent_id=fields.get("AgentID", ""),
            event=fields.get("Event"),
            event_key=fields.get("EventKey"),
            raw_fields=fields,
        )


def _split_utf8_chunks(text: str, max_bytes: int = 1850) -> list[str]:
    """Split text into UTF-8 byte-safe chunks for WeCom 2048-byte text message limit."""
    clean = (text or "").strip()
    if not clean:
        return []
    if len(clean.encode("utf-8")) <= max_bytes:
        return [clean]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_bytes = 0

    for line in clean.splitlines(keepends=True):
        line_bytes = len(line.encode("utf-8"))
        if line_bytes > max_bytes:
            if current_lines:
                chunks.append("".join(current_lines).strip())
                current_lines = []
                current_bytes = 0
            # Hard-split very long line by character
            buf = ""
            for ch in line:
                if len((buf + ch).encode("utf-8")) > max_bytes:
                    chunks.append(buf.strip())
                    buf = ch
                else:
                    buf += ch
            if buf.strip():
                chunks.append(buf.strip())
            continue

        if current_bytes + line_bytes > max_bytes and current_lines:
            chunks.append("".join(current_lines).strip())
            current_lines = [line]
            current_bytes = line_bytes
        else:
            current_lines.append(line)
            current_bytes += line_bytes

    if current_lines:
        chunks.append("".join(current_lines).strip())
    return [c for c in chunks if c]


class WeComClient:
    """Runtime WeCom client bound to Runa's hot-swappable RuntimeConfigManager."""

    def __init__(self) -> None:
        self._mem_token: str | None = None
        self._mem_token_expires_at: float = 0.0

    def _cfg(self) -> Any:
        from app.config import runtime_config

        return runtime_config

    @property
    def is_callback_configured(self) -> bool:
        c = self._cfg()
        return bool(
            c.wecom_corp_id
            and c.wecom_token
            and c.wecom_encoding_aes_key
            and len(c.wecom_encoding_aes_key.strip()) == 43
        )

    @property
    def is_push_configured(self) -> bool:
        c = self._cfg()
        return bool(
            c.wecom_enabled
            and c.wecom_corp_id
            and c.wecom_agent_id
            and c.wecom_corp_secret
        )

    def get_crypto(self) -> WeComCrypto:
        c = self._cfg()
        if not self.is_callback_configured:
            raise WeComCryptoError(
                "企业微信回调参数未配置完整（需要 WECOM_CORP_ID、WECOM_TOKEN 与 43 位 WECOM_ENCODING_AES_KEY）。"
            )
        return WeComCrypto(
            token=c.wecom_token,
            encoding_aes_key=c.wecom_encoding_aes_key,
            corp_id=c.wecom_corp_id,
        )

    def is_user_allowed(self, user_id: str) -> bool:
        c = self._cfg()
        allowed = c.wecom_allowed_users_list
        if not allowed:
            return True
        return user_id.strip() in allowed

    def clear_token_cache(self) -> None:
        self._mem_token = None
        self._mem_token_expires_at = 0.0

    async def get_access_token(self, *, force_refresh: bool = False) -> str:
        c = self._cfg()
        if not (c.wecom_corp_id and c.wecom_corp_secret):
            raise RuntimeError("企业微信 CorpID 或 CorpSecret 未配置")

        now = time.time()
        if not force_refresh and self._mem_token and now < self._mem_token_expires_at:
            return self._mem_token

        redis_key = f"runa:wecom:access_token:{c.wecom_corp_id}:{c.wecom_agent_id}"
        if not force_refresh:
            cached = await redis_store.get(redis_key)
            if cached:
                self._mem_token = cached
                self._mem_token_expires_at = now + 300
                return cached

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{WECOM_API_BASE}/gettoken",
                params={"corpid": c.wecom_corp_id, "corpsecret": c.wecom_corp_secret},
            )
            resp.raise_for_status()
            data = resp.json()

        errcode = int(data.get("errcode", -1))
        if errcode != 0 or not data.get("access_token"):
            raise RuntimeError(
                f"获取企业微信 access_token 失败 (errcode={errcode}): {data.get('errmsg', 'unknown')}"
            )

        token = str(data["access_token"])
        expires_in = max(600, int(data.get("expires_in", 7200)))
        ttl = max(300, expires_in - 300)
        self._mem_token = token
        self._mem_token_expires_at = now + ttl
        await redis_store.set_ex(redis_key, token, ttl)
        return token

    async def _post_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        token = await self.get_access_token()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{WECOM_API_BASE}/message/send",
                params={"access_token": token},
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        # Retry once if token expired (40014 / 42001)
        if int(data.get("errcode", 0)) in (40014, 42001):
            token = await self.get_access_token(force_refresh=True)
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{WECOM_API_BASE}/message/send",
                    params={"access_token": token},
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()

        if int(data.get("errcode", -1)) != 0:
            logger.warning("WeCom message/send error: %s", data)
        return data

    async def send_text(self, content: str, *, to_user: str | None = None) -> dict[str, Any]:
        """Push plain text message (chunked safely for WeChat Plugin compatibility)."""
        c = self._cfg()
        if not self.is_push_configured:
            return {"sent": False, "reason": "wecom_not_configured"}

        target = (to_user or c.wecom_default_to_user or "").strip()
        if not target:
            return {"sent": False, "reason": "no_target_user"}

        try:
            agent_id = int(c.wecom_agent_id)
        except (TypeError, ValueError):
            return {"sent": False, "reason": "invalid_agent_id"}

        chunks = _split_utf8_chunks(content)
        last_res: dict[str, Any] = {"errcode": 0}
        for chunk in chunks:
            last_res = await self._post_message(
                {
                    "touser": target,
                    "msgtype": "text",
                    "agentid": agent_id,
                    "text": {"content": chunk},
                    "safe": 0,
                }
            )
        return {
            "sent": int(last_res.get("errcode", -1)) == 0,
            "to_user": target,
            "chunks": len(chunks),
            "wecom_response": last_res,
        }

    async def send_textcard(
        self,
        *,
        title: str,
        description: str,
        url: str,
        btn_txt: str = "打开查看详情",
        to_user: str | None = None,
    ) -> dict[str, Any]:
        """Push clickable textcard (natively rendered in personal WeChat via WeCom plugin)."""
        c = self._cfg()
        if not self.is_push_configured:
            return {"sent": False, "reason": "wecom_not_configured"}

        target = (to_user or c.wecom_default_to_user or "").strip()
        if not target:
            return {"sent": False, "reason": "no_target_user"}

        try:
            agent_id = int(c.wecom_agent_id)
        except (TypeError, ValueError):
            return {"sent": False, "reason": "invalid_agent_id"}

        res = await self._post_message(
            {
                "touser": target,
                "msgtype": "textcard",
                "agentid": agent_id,
                "textcard": {
                    "title": title[:128],
                    "description": description[:512],
                    "url": url,
                    "btntxt": btn_txt[:16],
                },
            }
        )
        return {
            "sent": int(res.get("errcode", -1)) == 0,
            "to_user": target,
            "wecom_response": res,
        }

    async def push_runa_outbound_message(
        self,
        *,
        msg_type: str,
        content: str,
        card_payload: dict[str, Any] | None = None,
        to_user: str | None = None,
    ) -> dict[str, Any]:
        """Format and push a Runa outbound message/card to WeCom -> Personal WeChat."""
        if not self.is_push_configured:
            return {"sent": False, "reason": "wecom_not_configured"}

        payload = card_payload or {}
        target = (to_user or self._cfg().wecom_default_to_user or "").strip()
        if not target:
            return {"sent": False, "reason": "no_target_user"}

        # Skip noisy initial ack if desired, or keep concise
        extra_lines: list[str] = []
        if msg_type == "APPROVAL_CARD":
            apr_id = payload.get("approval_id", "")
            extra_lines.append(
                f"👉 直接回复「同意 {apr_id}」或「同意」确认锁单，回复「拒绝」取消。"
            )
        elif msg_type == "HUMAN_TAKEOVER_CARD":
            checkout_urls = payload.get("checkout_urls") or []
            for item in checkout_urls:
                if isinstance(item, dict) and item.get("url"):
                    extra_lines.append(f"🔗 {item.get('title', item.get('platform', '下单链接'))}：{item['url']}")
            if payload.get("takeover_type") == "REAL_PAYMENT_HANDOFF":
                extra_lines.append("👉 完成官方页面确认/支付后，请回复「已支付确认」或前往控制台登记真实订单号。")
            else:
                extra_lines.append("👉 刷新节点登录后回复「恢复重试」，或回复「改用公开价继续」。")

        full_text = content.strip()
        if extra_lines:
            full_text = f"{full_text}\n\n" + "\n".join(extra_lines)

        try:
            # If there is a primary clickable checkout URL and public console URL, also allow text push
            return await self.send_text(full_text, to_user=target)
        except Exception as exc:
            logger.warning("WeCom outbound push failed: %s", exc)
            return {"sent": False, "error": str(exc)}


wecom_client = WeComClient()
