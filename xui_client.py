import os
import json
import time
import uuid
import secrets
from dataclasses import dataclass
import asyncio
import httpx
import copy


def debug_log(*args, **kwargs):
    debug = os.getenv("DEBUG", "false").strip().lower()
    if debug in {"1", "true", "yes", "on"}:
        print(*args, **kwargs)

@dataclass
class XuiConfig:
    base_url: str
    username: str
    password: str
    web_base_path: str = ""
    api_prefix: str = "/panel/api/inbounds"


class XuiClient:
    def __init__(self, config: XuiConfig):
        self.config = config
        self.client = httpx.AsyncClient(
            base_url=self.config.base_url.rstrip("/"),
            timeout=httpx.Timeout(
                timeout=60.0,
                connect=30.0,
                read=60.0,
                write=30.0,
                pool=30.0,
            ),
            follow_redirects=True,
            trust_env=False,
        )
        self.logged_in = False

    async def get_inbound(self, inbound_id: int):
        result = await self.list_inbounds()

        if not result.get("success"):
            raise RuntimeError(f"x-ui list inbounds failed: {result}")

        for inbound in result.get("obj", []):
            if int(inbound.get("id")) == int(inbound_id):
                return inbound

        raise RuntimeError(f"Inbound not found: {inbound_id}")

    async def change_client_link(
        self,
        inbound_id: int,
        email: str,
    ):
        client, inbound = await self.get_client_from_inbound(inbound_id, email)

        old_uuid = client.get("id")
        if not old_uuid:
            raise RuntimeError(f"Client UUID not found for email: {email}")

        updated_client = copy.deepcopy(client)

        new_uuid = str(uuid.uuid4())
        new_sub_id = secrets.token_urlsafe(12).replace("-", "").replace("_", "")[:16]

        updated_client["id"] = new_uuid
        updated_client["subId"] = new_sub_id
        updated_client["enable"] = True

        result = await self.update_client(
            inbound_id=inbound_id,
            client_uuid=old_uuid,
            client_settings=updated_client,
        )

        return {
            "uuid": new_uuid,
            "sub_id": new_sub_id,
            "email": email,
            "raw": result,
        }

    async def get_client_from_inbound(self, inbound_id: int, email: str):
        inbound = await self.get_inbound(inbound_id)

        settings_raw = inbound.get("settings") or "{}"
        settings = json.loads(settings_raw)

        clients = settings.get("clients", [])

        for client in clients:
            if client.get("email") == email:
                return client, inbound

        raise RuntimeError(f"Client not found in inbound {inbound_id}: {email}")


    async def update_client(
        self,
        inbound_id: int,
        client_uuid: str,
        client_settings: dict,
    ):
        await self.ensure_login()

        url = self._path(f"{self.config.api_prefix}/updateClient/{client_uuid}")

        settings = {
            "clients": [client_settings]
        }

        payload = {
            "id": str(inbound_id),
            "settings": json.dumps(settings),
        }

        response = await self._request_with_retry("POST", url, data=payload)

        try:
            result = response.json()
        except Exception as e:
            raise RuntimeError(
                f"x-ui update client returned non-json response: {response.text}"
            ) from e

        if not result.get("success"):
            raise RuntimeError(f"x-ui update client failed: {result}")

        return result


    async def renew_client(
        self,
        inbound_id: int,
        email: str,
        add_volume_gb: int,
        add_duration_days: int,
    ):
        client, inbound = await self.get_client_from_inbound(inbound_id, email)

        updated_client = copy.deepcopy(client)

        now_ms = int(time.time() * 1000)

        old_total = int(updated_client.get("totalGB") or 0)
        add_bytes = add_volume_gb * 1024 * 1024 * 1024
        new_total = old_total + add_bytes

        old_expiry = int(updated_client.get("expiryTime") or 0)

        if old_expiry > now_ms:
            base_expiry = old_expiry
        else:
            base_expiry = now_ms

        new_expiry = base_expiry + (add_duration_days * 86400 * 1000)

        updated_client["totalGB"] = new_total
        updated_client["expiryTime"] = new_expiry
        updated_client["enable"] = True

        client_uuid = updated_client.get("id")
        if not client_uuid:
            raise RuntimeError(f"Client UUID not found for email: {email}")

        result = await self.update_client(
            inbound_id=inbound_id,
            client_uuid=client_uuid,
            client_settings=updated_client,
        )

        return {
            "uuid": client_uuid,
            "email": email,
            "total_bytes": new_total,
            "expiry_ms": new_expiry,
            "raw": result,
        }

    async def _request_with_retry(self, method: str, url: str, **kwargs):
        last_error = None

        for attempt in range(3):
            try:
                response = await self.client.request(method, url, **kwargs)
                response.raise_for_status()
                return response
            except (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError) as e:
                last_error = e
                debug_log(f"XUI request failed, retry {attempt + 1}/3:", repr(e))
                await asyncio.sleep(2)

        raise last_error

    def _path(self, path: str) -> str:
        web_base = self.config.web_base_path.strip("/")
        path = path.lstrip("/")
        if web_base:
            return f"/{web_base}/{path}"
        return f"/{path}"

    async def login(self):
        url = self._path("/login/")
        data = {
            "username": self.config.username,
            "password": self.config.password,
        }

        response = await self._request_with_retry("POST", url, data=data)

        result = response.json()
        if not result.get("success"):
            raise RuntimeError(f"x-ui login failed: {result}")

        self.logged_in = True
        return result

    async def ensure_login(self):
        if not self.logged_in:
            await self.login()

    async def list_inbounds(self):
        await self.ensure_login()
        url = self._path(f"{self.config.api_prefix}/list")
        response = await self.client.get(url)
        response.raise_for_status()
        return response.json()

    async def set_client_enable(
        self,
        inbound_id: int,
        email: str,
        enable: bool,
    ):
        client, inbound = await self.get_client_from_inbound(inbound_id, email)

        updated_client = copy.deepcopy(client)
        updated_client["enable"] = enable

        client_uuid = updated_client.get("id")
        if not client_uuid:
            raise RuntimeError(f"Client UUID not found for email: {email}")

        result = await self.update_client(
            inbound_id=inbound_id,
            client_uuid=client_uuid,
            client_settings=updated_client,
        )

        return result


    async def delete_client(
        self,
        inbound_id: int,
        client_uuid: str,
    ):
        await self.ensure_login()

        url = self._path(f"{self.config.api_prefix}/{inbound_id}/delClient/{client_uuid}")

        response = await self._request_with_retry("POST", url)

        try:
            result = response.json()
        except Exception as e:
            raise RuntimeError(
                f"x-ui delete client returned non-json response: {response.text}"
            ) from e

        if not result.get("success"):
            raise RuntimeError(f"x-ui delete client failed: {result}")

        return result



    async def add_client(
        self,
        inbound_id: int,
        telegram_id: int,
        volume_gb: int | None,
        duration_days: int,
        limit_ip: int = 0,
        email: str | None = None,
        comment: str | None = None,
        total_bytes: int | None = None,
    ):
        await self.ensure_login()

        client_uuid = str(uuid.uuid4())
        if email is None:
            email = f"tg_{telegram_id}_{int(time.time())}"
        sub_id = secrets.token_urlsafe(12).replace("-", "").replace("_", "")[:16]

        if total_bytes is None:
            if volume_gb is None:
                raise RuntimeError("Either volume_gb or total_bytes must be provided")
            total_bytes = volume_gb * 1024 * 1024 * 1024

        expiry_ms = int((time.time() + duration_days * 86400) * 1000)

        settings = {
            "clients": [
                {
                    "id": client_uuid,
                    "flow": "",
                    "email": email,
                    "limitIp": limit_ip,
                    "totalGB": total_bytes,
                    "expiryTime": expiry_ms,
                    "enable": True,
                    "tgId": str(telegram_id),
                    "subId": sub_id,
                    "comment": comment or f"telegram:{telegram_id}",
                    "reset": 0,
                }
            ]
        }

        url = self._path(f"{self.config.api_prefix}/addClient")

        payload = {
            "id": str(inbound_id),
            "settings": json.dumps(settings),
            "comment": comment or f"telegram:{telegram_id}",
        }

        debug_log("XUI ADD CLIENT URL:", url)
        debug_log("XUI ADD CLIENT PAYLOAD:", payload)

        response = await self._request_with_retry("POST", url, data=payload)
        
        debug_log("XUI ADD CLIENT STATUS:", response.status_code)
        debug_log("XUI ADD CLIENT TEXT:", response.text)

        response.raise_for_status()

        try:
            result = response.json()
        except Exception as e:
            raise RuntimeError(
                f"x-ui add client returned non-json response: {response.text}"
            ) from e

        if not result.get("success"):
            raise RuntimeError(f"x-ui add client failed: {result}")

        return {
            "uuid": client_uuid,
            "email": email,
            "sub_id": sub_id,
            "total_bytes": total_bytes,
            "expiry_ms": expiry_ms,
            "raw": result,
        }
    async def get_client_emails(self, inbound_id: int) -> set[str]:
        inbound = await self.get_inbound(inbound_id)

        settings_raw = inbound.get("settings") or "{}"
        settings = json.loads(settings_raw)

        clients = settings.get("clients", [])

        emails = set()

        for client in clients:
            email = client.get("email")
            if email:
                emails.add(email)

        return emails
    
    async def get_client_traffic(self, email: str):
        await self.ensure_login()
        url = self._path(f"{self.config.api_prefix}/getClientTraffics/{email}")
        response = await self.client.get(url)
        response.raise_for_status()
        return response.json()
    
    async def client_email_exists(self, inbound_id: int, email: str) -> bool:
        try:
            await self.get_client_from_inbound(inbound_id, email)
            return True
        except RuntimeError as e:
            if "Client not found" in str(e):
                return False
            raise

    async def close(self):
        await self.client.aclose()


def make_xui_client() -> XuiClient:
    return XuiClient(
        XuiConfig(
            base_url=os.getenv("XUI_BASE_URL"),
            username=os.getenv("XUI_USERNAME"),
            password=os.getenv("XUI_PASSWORD"),
            web_base_path=os.getenv("XUI_WEB_BASE_PATH", ""),
            api_prefix=os.getenv("XUI_API_PREFIX", "/panel/api/inbounds"),
        )
    )