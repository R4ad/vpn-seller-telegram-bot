import asyncio
import os
from dotenv import load_dotenv
from datetime import datetime
import math
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message
from aiogram.client.session.aiohttp import AiohttpSession
import json
import re
from urllib.parse import urlencode, quote, urlparse

from db import (
    init_db,
    seed_plans,
    add_user,
    get_plans,
    get_plan,
    create_order,
    save_order_receipt,
    get_order,
    update_order_status,
    add_service,
    get_user_services,
    update_service_status,
    get_service,
    update_service_limits,
    update_service_link_info,
    get_active_service_emails,
    archive_deleted_service,
    archive_inactive_service_emails,
    get_or_create_test_plan,
    user_has_test_order,
    get_pending_orders,
    get_admin_stats,
    get_order_detail_for_admin,
    get_service_detail_for_admin,
    search_services_for_admin,
    delete_service_from_db
)
from keyboards import (
    main_menu,
    plans_keyboard,
    admin_receipt_keyboard,
    force_join_keyboard,
    user_services_keyboard,
    service_detail_keyboard,
    confirm_change_link_keyboard,
    renew_services_keyboard,
    admin_orders_keyboard,
    admin_panel_keyboard,
    admin_order_detail_keyboard,
    admin_service_detail_keyboard,
    admin_services_keyboard,
    admin_confirm_delete_service_keyboard,
)
from xui_client import make_xui_client

load_dotenv()

def debug_log(*args, **kwargs):
    debug = os.getenv("DEBUG", "false").strip().lower()
    if debug in {"1", "true", "yes", "on"}:
        print(*args, **kwargs)

debug_log("TELEGRAM_PROXY =", os.getenv("TELEGRAM_PROXY"))
XUI_INBOUND_ID = int(os.getenv("XUI_INBOUND_ID", "0"))
XUI_SUB_BASE_URL = os.getenv("XUI_SUB_BASE_URL", "").strip()
XUI_CONFIG_HOST = os.getenv("XUI_CONFIG_HOST", "").strip()
SERVICE_CODE_PREFIX = os.getenv("SERVICE_CODE_PREFIX", "RJ").strip()
TEST_VOLUME_MB = int(os.getenv("TEST_VOLUME_MB", "50"))
TEST_PRICE = int(os.getenv("TEST_PRICE", "30000"))
TEST_DURATION_DAYS = int(os.getenv("TEST_DURATION_DAYS", "1"))
SERVICE_SELLER_USERNAME = os.getenv(
    "SERVICE_SELLER_USERNAME",
    "@v2ray_conf_melli",
).strip()

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN not found in .env")

TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip()

session = (
    AiohttpSession(proxy=TELEGRAM_PROXY)
    if TELEGRAM_PROXY
    else AiohttpSession()
)

bot = Bot(token=BOT_TOKEN, session=session)

ADMIN_IDS = {
    int(admin_id.strip())
    for admin_id in os.getenv("ADMIN_ID", "").split(",")
    if admin_id.strip().isdigit()
}
if not ADMIN_IDS:
    raise RuntimeError("ADMIN_ID not found in .env")

PAYMENT_CARD_TEXT = os.getenv(
    "PAYMENT_CARD_TEXT",
    "اطلاعات پرداخت تنظیم نشده است."
)

REQUIRED_CHANNEL_ID = os.getenv("REQUIRED_CHANNEL_ID", "").strip()
REQUIRED_CHANNEL_URL = os.getenv("REQUIRED_CHANNEL_URL", "").strip()
REQUIRED_CHANNEL_TITLE = os.getenv("REQUIRED_CHANNEL_TITLE", "کانال ما").strip()

dp = Dispatcher(storage=MemoryStorage())

def is_admin(telegram_id: int) -> bool:
    return telegram_id in ADMIN_IDS

class OrderStates(StatesGroup):
    waiting_for_receipt = State()

class AdminStates(StatesGroup):
    waiting_for_service_search = State()

def build_xui_email_by_number(number: int, order_type: str = "buy") -> tuple[str, str]:
    service_code = f"{SERVICE_CODE_PREFIX}{number:03d}"

    if order_type == "renew":
        order_type_text = "تمدید"
    elif order_type == "test":
        order_type_text = "تست"
    else:
        order_type_text = "خرید"

    xui_email = f"{service_code}-{order_type_text}-Telegram:{SERVICE_SELLER_USERNAME}"
    return service_code, xui_email


def extract_service_number_from_email(email: str) -> int | None:
    pattern = rf"^{re.escape(SERVICE_CODE_PREFIX)}(\d+)-"
    match = re.match(pattern, email or "")

    if not match:
        return None

    return int(match.group(1))


async def sync_deleted_services_from_xui(xui) -> set[str]:
    xui_emails = await xui.get_client_emails(XUI_INBOUND_ID)
    db_services = await get_active_service_emails()

    for service_id, xui_email in db_services:
        if xui_email not in xui_emails:
            await archive_deleted_service(service_id)

    return xui_emails

def get_order_type_text(order_type: str) -> str:
    if order_type == "renew":
        return "🔄 تمدید سرویس"
    if order_type == "test":
        return "🎁 اکانت تست"
    return "💎 خرید اشتراک"


def get_order_status_text(status: str) -> str:
    status_map = {
        "waiting_receipt": "در انتظار ارسال فیش",
        "waiting_admin": "در انتظار بررسی ادمین",
        "processing": "در حال پردازش",
        "approved": "تأیید شده",
        "rejected": "رد شده",
        "xui_or_db_error": "خطا در ساخت/ذخیره سرویس",
        "service_error": "خطای سرویس",
    }

    return status_map.get(status, status)


def build_admin_order_caption(order) -> str:
    (
        order_id,
        telegram_id,
        username,
        first_name,
        plan_id,
        plan_name,
        volume_gb,
        duration_days,
        amount,
        order_type,
        status,
        receipt_file_id,
        receipt_file_type,
        service_id,
        created_at,
        reviewed_at,
    ) = order

    username_text = f"@{username}" if username else "ندارد"
    first_name_text = first_name or "نامشخص"
    order_type_text = get_order_type_text(order_type)
    status_text = get_order_status_text(status)

    if order_type == "test":
        volume_text = f"{TEST_VOLUME_MB} مگابایت"
    else:
        volume_text = f"{volume_gb} گیگ"

    service_line = f"\nشماره سرویس: {service_id}" if service_id else ""

    return (
        "🧾 جزئیات سفارش\n\n"
        f"شماره سفارش: {order_id}\n"
        f"نوع سفارش: {order_type_text}\n"
        f"وضعیت: {status_text}\n"
        f"{service_line}\n\n"
        f"کاربر: {first_name_text}\n"
        f"یوزرنیم: {username_text}\n"
        f"تلگرام آیدی: {telegram_id}\n\n"
        f"پلن: {plan_name}\n"
        f"حجم: {volume_text}\n"
        f"مدت: {duration_days} روز\n"
        f"مبلغ: {amount:,} تومان\n\n"
        f"زمان ثبت: {created_at}\n"
        f"زمان بررسی: {reviewed_at or 'هنوز بررسی نشده'}"
    )

async def find_available_xui_email(xui, order_type: str = "buy") -> tuple[str, str]:
    await archive_inactive_service_emails()
    xui_emails = await sync_deleted_services_from_xui(xui)

    db_services = await get_active_service_emails()
    db_emails = {email for service_id, email in db_services}

    used_numbers = set()

    for email in xui_emails | db_emails:
        number = extract_service_number_from_email(email)
        if number is not None:
            used_numbers.add(number)

    number = 1
    while True:
        if number not in used_numbers:
            service_code, xui_email = build_xui_email_by_number(
                number,
                order_type=order_type,
            )

            if xui_email not in xui_emails and xui_email not in db_emails:
                return service_code, xui_email

        number += 1

def get_service_display_name(xui_email: str, service_id: int | None = None) -> str:
    if xui_email and "-" in xui_email:
        return xui_email.split("-", 1)[0]

    if service_id:
        return f"سرویس #{service_id}"

    return xui_email or "سرویس"

async def send_order_to_admins(order_id: int, user: Message, receipt_message: Message):
    order = await get_order(order_id)

    if not order:
        await user.answer("سفارش پیدا نشد.")
        return

    (
        order_id,
        telegram_id,
        plan_id,
        status,
        amount,
        order_type,
        receipt_file_id,
        receipt_file_type,
        created_at,
        plan_name,
        volume_gb,
        duration_days,
        order_service_id
    ) = order

    username = user.from_user.username
    username_text = f"@{username}" if username else "ندارد"
    if order_type == "renew":
        order_type_text = "تمدید سرویس"
    elif order_type == "test":
        order_type_text = "اکانت تست"
    else:
        order_type_text = "خرید اشتراک"

    volume_text = f"{TEST_VOLUME_MB} مگابایت" if order_type == "test" else f"{volume_gb} گیگ"

    caption = (
        "🧾 فیش واریزی جدید\n\n"
        f"شماره سفارش: {order_id}\n"
        f"نوع سفارش: {order_type_text}\n"
        f"کاربر: {user.from_user.full_name}\n"
        f"یوزرنیم: {username_text}\n"
        f"تلگرام آیدی: {telegram_id}\n\n"
        f"پلن: {plan_name}\n"
        f"حجم: {volume_text}\n"
        f"مدت: {duration_days} روز\n"
        f"مبلغ: {amount:,} تومان\n\n"
        "وضعیت: در انتظار بررسی ادمین"
    )

    if not ADMIN_IDS:
        await user.answer("هیچ ادمینی در تنظیمات ثبت نشده است.")
        return

    for admin_id in ADMIN_IDS:
        try:
            await bot.copy_message(
                chat_id=admin_id,
                from_chat_id=user.chat.id,
                message_id=receipt_message.message_id,
                caption=caption,
                reply_markup=admin_receipt_keyboard(order_id),
            )
        except Exception as e:
            debug_log(f"Failed to send receipt to admin {admin_id}: {e}")

async def user_is_joined(telegram_id: int) -> bool:
    if not REQUIRED_CHANNEL_ID:
        return True

    try:
        member = await bot.get_chat_member(REQUIRED_CHANNEL_ID, telegram_id)
    except Exception:
        return False

    status = member.status.value if hasattr(member.status, "value") else str(member.status)

    return status in {
        "creator",
        "administrator",
        "member",
    }


async def send_force_join_message(message: Message):
    if not REQUIRED_CHANNEL_URL:
        await message.answer(
            "عضویت اجباری فعال شده، اما لینک کانال در تنظیمات ثبت نشده است."
        )
        return

    await message.answer(
        f"برای استفاده از ربات، اول باید عضو {REQUIRED_CHANNEL_TITLE} بشی.\n\n"
        "بعد از عضویت، روی دکمه «✅ عضو شدم» بزن.",
        reply_markup=force_join_keyboard(REQUIRED_CHANNEL_URL),
    )


async def require_join(message: Message) -> bool:
    if await user_is_joined(message.from_user.id):
        return True

    await send_force_join_message(message)
    return False


async def show_main_menu(message: Message):
    await message.answer(
        "عضویتت تأیید شد ✅\n\n"
        "از منوی زیر استفاده کن:",
        reply_markup=main_menu(),
    )

def build_sub_link(sub_id: str) -> str:
    if not XUI_SUB_BASE_URL:
        return f"SUB_BASE_URL_NOT_SET/{sub_id}"

    return f"{XUI_SUB_BASE_URL.rstrip('/')}/{sub_id}"

def bytes_to_gb(value: int | float | None) -> float:
    if not value:
        return 0.0

    return round(value / 1024 / 1024 / 1024, 2)

def format_size_mb_gb(size_bytes: int) -> str:
    if size_bytes is None:
        return "نامشخص"

    mb = size_bytes / (1024 * 1024)
    gb = size_bytes / (1024 * 1024 * 1024)

    if gb >= 1:
        return f"{gb:.2f} گیگابایت"
    return f"{mb:.2f} مگابایت"


def format_total_size(size_bytes: int) -> str:
    if size_bytes is None or size_bytes <= 0:
        return "نامحدود"

    gb = size_bytes / (1024 * 1024 * 1024)

    if gb.is_integer():
        return f"{int(gb)} گیگابایت"
    return f"{gb:.2f} گیگابایت"


def format_expiry_pretty(expiry_ms: int) -> str:
    if not expiry_ms or expiry_ms <= 0:
        return "نامحدود"

    dt = datetime.fromtimestamp(expiry_ms / 1000)
    return dt.strftime("%Y/%m/%d %H:%M:%S")

def format_last_online_pretty(last_online_ms: int | None) -> str:
    if not last_online_ms or last_online_ms <= 0:
        return "نامشخص"

    dt = datetime.fromtimestamp(last_online_ms / 1000)
    return dt.strftime("%Y/%m/%d %H:%M:%S")

def format_expiry_ms(expiry_ms: int | None) -> str:
    if not expiry_ms:
        return "نامحدود"

    try:
        expiry_seconds = int(expiry_ms) / 1000
        expiry_date = datetime.fromtimestamp(expiry_seconds)
        return expiry_date.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "نامشخص"

def build_service_detail_text(
    *,
    service_id: int,
    plan_name: str,
    xui_email: str,
    total_bytes: int,
    used_bytes: int,
    expiry_ms: int,
    status: str,
    last_online_ms: int | None = None,
    client_name: str | None = None,
    service_location: str = "vip",
):
    remaining_bytes = max(total_bytes - used_bytes, 0) if total_bytes > 0 else 0

    if total_bytes > 0:
        remaining_percent = (remaining_bytes / total_bytes) * 100
    else:
        remaining_percent = 0

    status_text = "✅ فعال" if status == "active" else "❌ غیرفعال"

    total_text = format_total_size(total_bytes)
    used_text = format_size_mb_gb(used_bytes)
    remaining_text = (
        "نامحدود"
        if total_bytes <= 0
        else f"{format_size_mb_gb(remaining_bytes)} (%{remaining_percent:.1f})"
    )
    expiry_text = format_expiry_pretty(expiry_ms)
    last_online_text = format_last_online_pretty(last_online_ms)

    client_name = client_name or "نامشخص"
    display_name = get_service_display_name(xui_email, service_id)
    text = (
        f"📊 وضعیت سرویس: {status_text}\n"
        f"👤 نام سرویس: {display_name}\n\n"

        f"🌍 موقعیت سرویس: {service_location}\n"
        f"📦 نام محصول: {plan_name}\n\n"

        f"🔋 ترافیک: {total_text}\n"
        f"📥 حجم مصرفی: {used_text}\n"
        f"💢 حجم باقی‌مانده: {remaining_text}\n\n"

        f"📅 تاریخ اتمام: {expiry_text}\n\n"

        f"📶 آخرین زمان اتصال: {last_online_text}\n"
        f"🔄 آخرین زمان آپدیت لینک اشتراک: نامشخص\n"
        f"#️⃣ کلاینت متصل‌شده: {client_name}\n\n"

        f"💡 برای قطع دسترسی دیگران کافیست روی گزینه \"تغییر لینک\" کلیک کنید."
    )

    return text

async def change_service_link(service_id: int, telegram_id: int):
    service = await get_service(
        service_id=service_id,
        telegram_id=telegram_id,
    )

    if not service:
        raise RuntimeError("Service not found")

    (
        service_id,
        service_telegram_id,
        plan_id,
        plan_name,
        order_id,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    if status != "active":
        raise RuntimeError(f"Service is not active: {status}")

    xui = make_xui_client()

    try:
        changed = await xui.change_client_link(
            inbound_id=xui_inbound_id,
            email=xui_email,
        )

        new_sub_link = build_sub_link(changed["sub_id"])

        await update_service_link_info(
            service_id=service_id,
            xui_uuid=changed["uuid"],
            xui_sub_id=changed["sub_id"],
            sub_link=new_sub_link,
        )

        return {
            "service_id": service_id,
            "uuid": changed["uuid"],
            "sub_id": changed["sub_id"],
            "sub_link": new_sub_link,
            "email": xui_email,
        }

    finally:
        await xui.close()

def parse_xui_traffic_result(result: dict) -> dict:
    """
    خروجی x-ui در نسخه‌های مختلف ممکن است کمی فرق داشته باشد.
    معمولاً اطلاعات داخل obj است.
    """
    obj = result.get("obj") if isinstance(result, dict) else None

    if isinstance(obj, list):
        obj = obj[0] if obj else {}

    if not isinstance(obj, dict):
        obj = {}

    up = int(obj.get("up") or 0)
    down = int(obj.get("down") or 0)
    total = int(obj.get("total") or 0)
    expiry_time = int(obj.get("expiryTime") or 0)
    enable = obj.get("enable")

    used = up + down

    remaining = total - used if total > 0 else 0
    if remaining < 0:
        remaining = 0

    return {
        "up": up,
        "down": down,
        "used": used,
        "total": total,
        "remaining": remaining,
        "expiry_time": expiry_time,
        "enable": enable,
    }

def xui_client_not_found(result: dict) -> bool:
    if not isinstance(result, dict):
        return False

    if result.get("success") is not False:
        return False

    msg = str(result.get("msg") or "").lower()

    return (
        "inbound not found for email" in msg
        or "client not found" in msg
        or "not found" in msg
    )

async def get_service_usage_text(
    service_id: int,
    plan_name: str,
    xui_email: str,
    sub_link: str,
    fallback_total_bytes: int,
    fallback_expiry_ms: int,
    status: str,
) -> str:
    xui = make_xui_client()

    try:
        traffic_result = await xui.get_client_traffic(xui_email)
        debug_log("XUI TRAFFIC RESULT:", traffic_result)

        if xui_client_not_found(traffic_result):
            await update_service_status(service_id, "deleted_from_xui")

            return (
                f"📊 وضعیت سرویس: ❌ حذف‌شده\n"
                f"👤 نام سرویس: {xui_email}\n\n"
                f"📦 نام محصول: {plan_name}\n\n"
                "این سرویس در پنل x-ui پیدا نشد و از لیست سرویس‌های فعال حذف شد."
            )

        traffic = parse_xui_traffic_result(traffic_result)

        used_bytes = traffic.get("used", 0)
        total_bytes = traffic.get("total") or fallback_total_bytes
        expiry_ms = traffic.get("expiry_time") or fallback_expiry_ms
        last_online_ms = None

        client_name = traffic.get("client_name") or "نامشخص"

        return build_service_detail_text(
            service_id=service_id,
            plan_name=plan_name,
            xui_email=xui_email,
            total_bytes=total_bytes,
            used_bytes=used_bytes,
            expiry_ms=expiry_ms,
            status=status,
            last_online_ms=last_online_ms,
            client_name=client_name,
            service_location="vip",
        )

    except Exception as e:
        return (
            f"📊 وضعیت سرویس: ⚠️ خطا\n"
            f"👤 نام سرویس: {xui_email}\n\n"
            f"📦 نام محصول: {plan_name}\n\n"
            f"خطا در دریافت اطلاعات مصرف:\n{e}"
        )

    finally:
        await xui.close()

def get_config_host() -> str:
    if XUI_CONFIG_HOST:
        return XUI_CONFIG_HOST

    # fallback اگر در env ست نشده بود
    for value in [XUI_SUB_BASE_URL, os.getenv("XUI_BASE_URL", "")]:
        if value:
            parsed = urlparse(value)
            if parsed.hostname:
                return parsed.hostname

    raise RuntimeError("XUI_CONFIG_HOST not set in .env")


async def get_inbound_by_id(inbound_id: int):
    xui = make_xui_client()

    try:
        result = await xui.list_inbounds()

        if not result.get("success"):
            raise RuntimeError(f"x-ui list inbounds failed: {result}")

        for inbound in result.get("obj", []):
            if int(inbound.get("id")) == int(inbound_id):
                return inbound

        raise RuntimeError(f"Inbound not found: {inbound_id}")

    finally:
        await xui.close()


def build_vless_link_from_inbound(
    *,
    inbound: dict,
    uuid: str,
    email: str,
) -> str:
    protocol = inbound.get("protocol")
    if protocol != "vless":
        raise RuntimeError(f"Only vless is supported now. Protocol: {protocol}")

    server = get_config_host()
    port = inbound.get("port")

    stream_settings_raw = inbound.get("streamSettings") or "{}"
    stream_settings = json.loads(stream_settings_raw)

    network = stream_settings.get("network", "tcp")
    security = stream_settings.get("security", "none")

    params = {
        "type": network,
        "encryption": "none",
        "security": security,
    }

    # TLS / REALITY / NONE
    if security == "tls":
        tls_settings = stream_settings.get("tlsSettings", {})

        sni = tls_settings.get("serverName")
        if sni:
            params["sni"] = sni

        alpn = tls_settings.get("alpn")
        if isinstance(alpn, list) and alpn:
            params["alpn"] = ",".join(alpn)

        settings = tls_settings.get("settings", {})
        fp = settings.get("fingerprint")
        if fp:
            params["fp"] = fp

    elif security == "reality":
        reality_settings = stream_settings.get("realitySettings", {})

        sni = reality_settings.get("serverNames", [""])[0]
        if sni:
            params["sni"] = sni

        public_key = reality_settings.get("settings", {}).get("publicKey")
        if public_key:
            params["pbk"] = public_key

        short_ids = reality_settings.get("shortIds", [])
        if short_ids:
            params["sid"] = short_ids[0]

        fp = reality_settings.get("settings", {}).get("fingerprint")
        if fp:
            params["fp"] = fp

    # Transport settings
    if network == "ws":
        ws_settings = stream_settings.get("wsSettings", {})
        path = ws_settings.get("path")
        if path:
            params["path"] = path

        headers = ws_settings.get("headers", {})
        host = headers.get("Host")
        if host:
            params["host"] = host

    elif network == "grpc":
        grpc_settings = stream_settings.get("grpcSettings", {})
        service_name = grpc_settings.get("serviceName")
        if service_name:
            params["serviceName"] = service_name

        mode = grpc_settings.get("multiMode")
        if mode is not None:
            params["mode"] = "multi" if mode else "gun"

    elif network == "xhttp":
        xhttp_settings = stream_settings.get("xhttpSettings", {})

        path = xhttp_settings.get("path")
        if path:
            params["path"] = path

        host = xhttp_settings.get("host")
        if host:
            params["host"] = host

        mode = xhttp_settings.get("mode")
        if mode:
            params["mode"] = mode

    elif network == "tcp":
        tcp_settings = stream_settings.get("tcpSettings", {})
        header = tcp_settings.get("header", {})
        header_type = header.get("type")

        if header_type and header_type != "none":
            params["headerType"] = header_type

    query = urlencode(params)
    name = quote(email, safe="")

    return f"vless://{uuid}@{server}:{port}?{query}#{name}"

def build_admin_service_text(service) -> str:
    (
        service_id,
        telegram_id,
        username,
        first_name,
        plan_name,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    username_text = f"@{username}" if username else "ندارد"
    first_name_text = first_name or "نامشخص"
    display_name = get_service_display_name(xui_email, service_id)

    status_text = {
        "active": "✅ فعال",
        "disabled": "⛔️ غیرفعال",
        "deleted": "🗑 حذف‌شده",
        "deleted_from_xui": "❌ حذف‌شده از پنل",
    }.get(status, status)

    return (
        "📦 جزئیات سرویس\n\n"
        f"نام سرویس: {display_name}\n"
        f"وضعیت دیتابیس: {status_text}\n"
        f"Inbound ID: {xui_inbound_id}\n\n"
        f"کاربر: {first_name_text}\n"
        f"یوزرنیم: {username_text}\n"
        f"تلگرام آیدی: {telegram_id}\n\n"
        f"پلن: {plan_name}\n"
        f"حجم کل: {format_total_size(total_bytes)}\n"
        f"تاریخ انقضا: {format_expiry_pretty(expiry_ms)}\n\n"
        f"ایمیل x-ui:\n{xui_email}\n\n"
        f"UUID:\n{xui_uuid}\n\n"
        f"Sub ID:\n{xui_sub_id}\n\n"
        f"لینک اشتراک:\n{sub_link}\n\n"
        f"تاریخ ساخت: {created_at}"
    )

async def get_admin_service_or_answer(callback: CallbackQuery, service_id: int):
    service = await get_service_detail_for_admin(service_id)

    if not service:
        await callback.answer("سرویس پیدا نشد.", show_alert=True)
        return None

    return service

async def show_service_detail(
    callback: CallbackQuery,
    service_id: int,
    edit_message: bool = True,
):
    service = await get_service(
        service_id=service_id,
        telegram_id=callback.from_user.id,
    )

    if not service:
        await callback.answer("سرویس پیدا نشد.", show_alert=True)
        return

    (
        service_id,
        telegram_id,
        plan_id,
        plan_name,
        order_id,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    text = await get_service_usage_text(
        service_id=service_id,
        plan_name=plan_name,
        xui_email=xui_email,
        sub_link=sub_link,
        fallback_total_bytes=total_bytes,
        fallback_expiry_ms=expiry_ms,
        status=status,
    )

    keyboard = service_detail_keyboard(service_id)

    if edit_message:
        try:
            await callback.message.edit_text(
                text,
                reply_markup=keyboard,
            )
        except Exception:
            await callback.message.answer(
                text,
                reply_markup=keyboard,
            )
    else:
        await callback.message.answer(
            text,
            reply_markup=keyboard,
        )

@dp.message(CommandStart())
async def start_handler(message: Message):
    await add_user(
        telegram_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
    )

    if not await user_is_joined(message.from_user.id):
        await send_force_join_message(message)
        return

    await message.answer(
        "سلام 👋\n"
        "به ربات فروش Rare VPN خوش اومدی.\n\n"
        "از منوی زیر استفاده کن.☺️",
        reply_markup=main_menu(),
    )


@dp.callback_query(F.data == "check_join")
async def check_join_callback(callback: CallbackQuery):
    if await user_is_joined(callback.from_user.id):
        await callback.answer("عضویت تأیید شد ✅")

        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        await show_main_menu(callback.message)
        return

    await callback.answer(
        "هنوز عضویتت تأیید نشد. اول عضو کانال شو، بعد دوباره بزن.",
        show_alert=True,
    )

@dp.message(Command("admin"))
async def admin_panel_handler(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔️ شما دسترسی ادمین ندارید.")
        return

    await message.answer(
        "🛠 پنل مدیریت\n\n"
        "یکی از گزینه‌های زیر را انتخاب کن:",
        reply_markup=admin_panel_keyboard(),
    )

@dp.callback_query(F.data == "admin_back")
async def admin_back_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    await callback.answer()

    await callback.message.edit_text(
        "🛠 پنل مدیریت\n\n"
        "یکی از گزینه‌های زیر را انتخاب کن:",
        reply_markup=admin_panel_keyboard(),
    )

@dp.callback_query(F.data.startswith("admin_service_disable:"))
async def admin_service_disable_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    service_id = int(callback.data.split(":", 1)[1])
    service = await get_admin_service_or_answer(callback, service_id)
    if not service:
        return

    (
        service_id,
        telegram_id,
        username,
        first_name,
        plan_name,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    await callback.answer("در حال غیرفعال‌سازی...")

    xui = make_xui_client()
    try:
        await xui.set_client_enable(
            inbound_id=xui_inbound_id,
            email=xui_email,
            enable=False,
        )
    finally:
        await xui.close()

    await update_service_status(service_id, "disabled")

    updated_service = await get_service_detail_for_admin(service_id)

    await callback.message.edit_text(
        "⛔️ سرویس غیرفعال شد.\n\n"
        + build_admin_service_text(updated_service),
        reply_markup=admin_service_detail_keyboard(service_id),
    )

@dp.callback_query(F.data.startswith("admin_service_enable:"))
async def admin_service_enable_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    service_id = int(callback.data.split(":", 1)[1])
    service = await get_admin_service_or_answer(callback, service_id)
    if not service:
        return

    (
        service_id,
        telegram_id,
        username,
        first_name,
        plan_name,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    await callback.answer("در حال فعال‌سازی...")

    xui = make_xui_client()
    try:
        await xui.set_client_enable(
            inbound_id=xui_inbound_id,
            email=xui_email,
            enable=True,
        )
    finally:
        await xui.close()

    await update_service_status(service_id, "active")

    updated_service = await get_service_detail_for_admin(service_id)

    await callback.message.edit_text(
        "✅ سرویس فعال شد.\n\n"
        + build_admin_service_text(updated_service),
        reply_markup=admin_service_detail_keyboard(service_id),
    )

@dp.callback_query(F.data.startswith("admin_service_delete:"))
async def admin_service_delete_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    service_id = int(callback.data.split(":", 1)[1])

    service = await get_admin_service_or_answer(callback, service_id)
    if not service:
        return

    (
        service_id,
        telegram_id,
        username,
        first_name,
        plan_name,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    await callback.answer("در حال حذف سرویس...")

    xui = make_xui_client()
    try:
        await xui.delete_client(
            inbound_id=xui_inbound_id,
            client_uuid=xui_uuid,
        )
    except Exception as e:
        await callback.message.edit_text(
            "⚠️ حذف سرویس از x-ui خطا داد.\n\n"
            "به همین دلیل سرویس از دیتابیس حذف نشد.\n\n"
            f"خطا:\n{type(e).__name__}: {e}\n\n"
            + build_admin_service_text(service),
            reply_markup=admin_service_detail_keyboard(service_id),
        )
        return
    finally:
        await xui.close()

    await delete_service_from_db(service_id)

    await callback.message.edit_text(
        "🗑 سرویس با موفقیت از x-ui و دیتابیس حذف شد.",
        reply_markup=admin_panel_keyboard(),
    )

@dp.callback_query(F.data.startswith("admin_service_change_link:"))
async def admin_service_change_link_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    service_id = int(callback.data.split(":", 1)[1])

    service = await get_admin_service_or_answer(callback, service_id)
    if not service:
        return

    (
        service_id,
        telegram_id,
        username,
        first_name,
        plan_name,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    await callback.answer("در حال تغییر لینک...")

    try:
        result = await change_service_link(
            service_id=service_id,
            telegram_id=telegram_id,
        )
    except Exception as e:
        await callback.message.answer(
            "خطا در تغییر لینک سرویس ❌\n\n"
            f"{type(e).__name__}: {e}"
        )
        return

    updated_service = await get_service_detail_for_admin(service_id)

    await callback.message.edit_text(
        "✅ لینک سرویس تغییر کرد.\n\n"
        "لینک جدید:\n"
        f"{result['sub_link']}\n\n"
        + build_admin_service_text(updated_service),
        reply_markup=admin_service_detail_keyboard(service_id),
    )

@dp.callback_query(F.data.startswith("admin_service_sub:"))
async def admin_service_sub_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    service_id = int(callback.data.split(":", 1)[1])
    service = await get_admin_service_or_answer(callback, service_id)
    if not service:
        return

    sub_link = service[9]
    xui_email = service[6]

    await callback.answer("لینک ارسال شد ✅")

    await callback.message.answer(
        f"🔗 لینک اشتراک سرویس:\n\n{xui_email}\n\n{sub_link}"
    )

@dp.callback_query(F.data.startswith("admin_service_config:"))
async def admin_service_config_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    service_id = int(callback.data.split(":", 1)[1])
    service = await get_admin_service_or_answer(callback, service_id)
    if not service:
        return

    (
        service_id,
        telegram_id,
        username,
        first_name,
        plan_name,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    await callback.answer("در حال ساخت کانفیگ...")

    try:
        inbound = await get_inbound_by_id(xui_inbound_id)

        config_link = build_vless_link_from_inbound(
            inbound=inbound,
            uuid=xui_uuid,
            email=xui_email,
        )
    except Exception as e:
        await callback.message.answer(
            "خطا در ساخت کانفیگ مستقیم ❌\n\n"
            f"{type(e).__name__}: {e}"
        )
        return

    await callback.message.answer(
        f"📗 کانفیگ مستقیم سرویس:\n\n{xui_email}\n\n{config_link}"
    )

@dp.callback_query(F.data == "admin_pending_orders")
async def admin_pending_orders_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    orders = await get_pending_orders()

    if not orders:
        await callback.answer()
        await callback.message.edit_text(
            "📥 سفارش‌های در انتظار\n\n"
            "فعلاً سفارشی در انتظار بررسی نیست.",
            reply_markup=admin_panel_keyboard(),
        )
        return

    await callback.answer()

    await callback.message.edit_text(
        "📥 سفارش‌های در انتظار بررسی:\n\n"
        "برای مشاهده جزئیات، روی سفارش بزن:",
        reply_markup=admin_orders_keyboard(orders),
    )

@dp.callback_query(F.data.startswith("admin_service_delete_confirm:"))
async def admin_service_delete_confirm_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    service_id = int(callback.data.split(":", 1)[1])

    service = await get_admin_service_or_answer(callback, service_id)
    if not service:
        return

    text = build_admin_service_text(service)

    await callback.answer()

    await callback.message.edit_text(
        "⚠️ حذف سرویس\n\n"
        "با این کار سرویس از x-ui حذف می‌شود و در دیتابیس هم وضعیت آن deleted می‌شود.\n\n"
        "آیا مطمئنی؟\n\n"
        + text,
        reply_markup=admin_confirm_delete_service_keyboard(service_id),
    )

@dp.callback_query(F.data == "admin_stats")
async def admin_stats_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    stats = await get_admin_stats()

    text = (
        "📊 آمار کلی ربات\n\n"
        f"👥 تعداد کاربران: {stats['users_count']}\n"
        f"📦 سرویس‌های فعال: {stats['active_services_count']}\n"
        f"📥 سفارش‌های در انتظار: {stats['pending_orders_count']}\n"
        f"✅ سفارش‌های تأییدشده: {stats['approved_orders_count']}\n"
        f"🎁 اکانت تست‌های فعال‌شده: {stats['test_orders_count']}\n\n"
        f"💰 فروش کل: {stats['total_sales']:,} تومان"
    )

    await callback.answer()

    await callback.message.edit_text(
        text,
        reply_markup=admin_panel_keyboard(),
    )

@dp.callback_query(F.data == "admin_service_search")
async def admin_service_search_callback(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    await state.set_state(AdminStates.waiting_for_service_search)

    await callback.answer()

    await callback.message.edit_text(
        "📦 مدیریت سرویس‌ها\n\n"
        "کد سرویس، تلگرام آیدی، یوزرنیم یا ایمیل x-ui را ارسال کن.\n\n"
        "مثال:\n"
        "RJ001\n"
        "5088354218\n"
        "@username"
    )

@dp.message(AdminStates.waiting_for_service_search)
async def admin_service_search_message(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await message.answer("⛔️ شما دسترسی ادمین ندارید.")
        await state.clear()
        return

    query = message.text.strip()

    if not query:
        await message.answer("عبارت جستجو نمی‌تواند خالی باشد.")
        return

    if query.startswith("@"):
        query = query[1:]

    services = await search_services_for_admin(query)

    await state.clear()

    if not services:
        await message.answer(
            "نتیجه‌ای پیدا نشد ❌\n\n"
            "دوباره از پنل ادمین جستجو کن.",
            reply_markup=admin_panel_keyboard(),
        )
        return

    await message.answer(
        "📦 نتیجه جستجوی سرویس‌ها:\n\n"
        "یکی از سرویس‌ها را انتخاب کن:",
        reply_markup=admin_services_keyboard(services),
    )

@dp.callback_query(F.data.startswith("admin_service_detail:"))
async def admin_service_detail_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    service_id = int(callback.data.split(":", 1)[1])

    service = await get_service_detail_for_admin(service_id)

    if not service:
        await callback.answer("سرویس پیدا نشد.", show_alert=True)
        return

    text = build_admin_service_text(service)

    await callback.answer()

    try:
        await callback.message.edit_text(
            text,
            reply_markup=admin_service_detail_keyboard(service_id),
        )
    except Exception:
        await callback.message.answer(
            text,
            reply_markup=admin_service_detail_keyboard(service_id),
        )

@dp.callback_query(F.data.startswith("admin_order_detail:"))
async def admin_order_detail_callback(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    order_id = int(callback.data.split(":", 1)[1])

    order = await get_order_detail_for_admin(order_id)

    if not order:
        await callback.answer("سفارش پیدا نشد.", show_alert=True)
        return

    (
        order_id,
        telegram_id,
        username,
        first_name,
        plan_id,
        plan_name,
        volume_gb,
        duration_days,
        amount,
        order_type,
        status,
        receipt_file_id,
        receipt_file_type,
        service_id,
        created_at,
        reviewed_at,
    ) = order

    caption = build_admin_order_caption(order)

    await callback.answer()

    # اگر فیش وجود داشت، همان فیش را با کپشن و دکمه‌های تأیید/رد برای ادمین بفرست
    if receipt_file_id:
        if receipt_file_type == "photo":
            await callback.message.answer_photo(
                photo=receipt_file_id,
                caption=caption,
                reply_markup=admin_order_detail_keyboard(order_id),
            )
        elif receipt_file_type == "document":
            await callback.message.answer_document(
                document=receipt_file_id,
                caption=caption,
                reply_markup=admin_order_detail_keyboard(order_id),
            )
        else:
            await callback.message.answer(
                caption,
                reply_markup=admin_order_detail_keyboard(order_id),
            )
        return

    # اگر به هر دلیل فیش نداشت، فقط متن سفارش را نشان بده
    await callback.message.edit_text(
        caption,
        reply_markup=admin_order_detail_keyboard(order_id),
    )

@dp.message(OrderStates.waiting_for_receipt, F.photo | F.document)
async def receive_receipt_handler(message: Message, state: FSMContext):
    data = await state.get_data()
    order_id = data.get("order_id")

    if not order_id:
        await message.answer("سفارش فعالی پیدا نشد. لطفاً دوباره خرید را شروع کن.")
        await state.clear()
        return

    if message.photo:
        receipt_file_id = message.photo[-1].file_id
        receipt_file_type = "photo"
    elif message.document:
        receipt_file_id = message.document.file_id
        receipt_file_type = "document"
    else:
        await message.answer("لطفاً عکس فیش یا فایل رسید را ارسال کن.")
        return

    await save_order_receipt(
        order_id=order_id,
        receipt_file_id=receipt_file_id,
        receipt_file_type=receipt_file_type,
    )

    await send_order_to_admins(order_id, message, message)

    await message.answer(
        "فیش شما دریافت شد ✅\n"
        "بعد از بررسی ادمین، نتیجه همینجا اعلام می‌شود\n."
        "تایید رسید شما ۱ دقیقه تا ۲ ساعت زمان میبرد."
    )

    await state.clear()

@dp.callback_query(F.data.startswith("service_change_link:"))
async def service_change_link_callback(callback: CallbackQuery):
    service_id = int(callback.data.split(":", 1)[1])

    service = await get_service(
        service_id=service_id,
        telegram_id=callback.from_user.id,
    )

    if not service:
        await callback.answer("سرویس پیدا نشد.", show_alert=True)
        return

    await callback.answer()

    await callback.message.edit_text(
        "⚠️ تغییر لینک سرویس\n\n"
        "با انجام این کار، لینک قبلی و کانفیگ‌های قبلی این سرویس از کار می‌افتند.\n\n"
        "بعد از تغییر لینک، باید لینک جدید را دوباره داخل برنامه وارد کنی.\n\n"
        "آیا مطمئنی؟",
        reply_markup=confirm_change_link_keyboard(service_id),
    )

@dp.callback_query(F.data.startswith("confirm_change_link:"))
async def confirm_change_link_callback(callback: CallbackQuery):
    service_id = int(callback.data.split(":", 1)[1])

    await callback.answer("در حال تغییر لینک...")

    try:
        result = await change_service_link(
            service_id=service_id,
            telegram_id=callback.from_user.id,
        )

    except Exception as e:
        await callback.message.answer(
            "خطا در تغییر لینک ❌\n\n"
            f"{type(e).__name__}: {e}"
        )
        return

    await callback.message.edit_text(
        "✅ لینک سرویس با موفقیت تغییر کرد.\n\n"
        "🔗 لینک اشتراک جدید:\n\n"
        f"{result['sub_link']}\n\n"
        "لینک قبلی دیگر قابل استفاده نیست.",
        reply_markup=service_detail_keyboard(service_id),
    )

@dp.message(OrderStates.waiting_for_receipt)
async def invalid_receipt_handler(message: Message):
    await message.answer(
        "لطفاً فقط عکس فیش یا فایل رسید را ارسال کن."
    )


@dp.message(F.text == "💎 خرید اشتراک")
async def buy_subscription_handler(message: Message):
    if not await require_join(message):
        return

    plans = await get_plans()

    if not plans:
        await message.answer("فعلاً پلنی ثبت نشده.")
        return

    await message.answer(
        "یکی از پلن‌های زیر را انتخاب کن:",
        reply_markup=plans_keyboard(plans, action="buy"),
    )


@dp.message(F.text.in_(["🔄 تمدید سرویس", "تمدید سرویس"]))
async def renew_service_handler(message: Message):
    if not await require_join(message):
        return

    services = await get_user_services(message.from_user.id)

    if not services:
        await message.answer(
            "🔄 تمدید سرویس\n\n"
            "هنوز سرویس فعالی نداری که بخوای تمدیدش کنی.\n\n"
            "برای خرید سرویس جدید، از منوی اصلی گزینه «💎 خرید اشتراک» رو بزن."
        )
        return

    await message.answer(
        "🔄 تمدید سرویس\n\n"
        "اول سرویس موردنظرت رو برای تمدید انتخاب کن:",
        reply_markup=renew_services_keyboard(services),
    )


@dp.callback_query(F.data.startswith("buy:"))
async def plan_selected_callback(callback: CallbackQuery, state: FSMContext):
    action, plan_id_str = callback.data.split(":", 1)
    plan_id = int(plan_id_str)

    plan = await get_plan(plan_id)
    if not plan:
        await callback.answer("پلن پیدا نشد.", show_alert=True)
        return

    plan_id, name, volume_gb, duration_days, price = plan

    order_id = await create_order(
        telegram_id=callback.from_user.id,
        plan_id=plan_id,
        amount=price,
        order_type=action,
    )

    await state.set_state(OrderStates.waiting_for_receipt)
    await state.update_data(order_id=order_id)

    order_type_text = "تمدید سرویس" if action == "renew" else "خرید اشتراک"

    await callback.message.answer(
        f"سفارش شما ثبت شد ✅\n\n"
        f"⭕️نوع سفارش: {order_type_text}\n"
        f"شماره سفارش: {order_id}\n"
        f"⭕️پلن: {name}\n"
        f"⛗حجم: {volume_gb} گیگ\n"
        f"🗓️مدت: {duration_days} روز\n"
        f"💰مبلغ: {price:,} تومان\n\n"
        f"{PAYMENT_CARD_TEXT}\n\n"
        "بعد از پرداخت، عکس فیش یا فایل رسید را همینجا ارسال کن."
    )

    await callback.answer()

@dp.callback_query(F.data.startswith("renew:"))
async def old_renew_callback(callback: CallbackQuery):
    services = await get_user_services(callback.from_user.id)

    if not services:
        await callback.answer("سرویس فعالی برای تمدید نداری.", show_alert=True)
        return

    await callback.answer("اول باید سرویس موردنظر را انتخاب کنی.")

    await callback.message.answer(
        "🔄 تمدید سرویس\n\n"
        "برای تمدید، اول یکی از سرویس‌های فعال خودت رو انتخاب کن:",
        reply_markup=renew_services_keyboard(services),
    )

@dp.message(F.text.in_(["🎁 اکانت تست", "اکانت تست"]))
async def test_account_handler(message: Message, state: FSMContext):
    if not await require_join(message):
        return

    if await user_has_test_order(message.from_user.id):
        await message.answer(
            "🎁 اکانت تست\n\n"
            "شما قبلاً اکانت تست دریافت کرده‌ای یا یک سفارش تست در حال بررسی داری.\n\n"
            "برای خرید سرویس اصلی، از گزینه «💎 خرید اشتراک» استفاده کن."
        )
        return

    plan = await get_or_create_test_plan(
        volume_mb=TEST_VOLUME_MB,
        duration_days=TEST_DURATION_DAYS,
        price=TEST_PRICE,
    )

    plan_id, name, volume_gb, duration_days, price = plan

    order_id = await create_order(
        telegram_id=message.from_user.id,
        plan_id=plan_id,
        amount=price,
        order_type="test",
    )

    await state.set_state(OrderStates.waiting_for_receipt)
    await state.update_data(order_id=order_id)

    await message.answer(
        "🎁 سفارش اکانت تست ثبت شد ✅\n\n"
        f"شماره سفارش: {order_id}\n"
        f"پلن: {name}\n"
        f"حجم: {TEST_VOLUME_MB} مگابایت\n"
        f"مدت: {TEST_DURATION_DAYS} روز\n"
        f"مبلغ: {price:,} تومان\n\n"
        f"{PAYMENT_CARD_TEXT}\n\n"
        "بعد از پرداخت، عکس فیش یا فایل رسید را همینجا ارسال کن."
    )

async def renew_xui_service_for_order(
    *,
    order_id: int,
    service_id: int,
    telegram_id: int,
    plan_id: int,
    volume_gb: int,
    duration_days: int,
):
    service = await get_service(
        service_id=service_id,
        telegram_id=telegram_id,
    )

    if not service:
        raise RuntimeError("Service not found for renew")

    (
        service_id,
        service_telegram_id,
        service_plan_id,
        service_plan_name,
        service_order_id,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    if status != "active":
        raise RuntimeError(f"Service is not active: {status}")

    xui = make_xui_client()

    try:
        renewed = await xui.renew_client(
            inbound_id=xui_inbound_id,
            email=xui_email,
            add_volume_gb=volume_gb,
            add_duration_days=duration_days,
        )

        await update_service_limits(
            service_id=service_id,
            total_bytes=renewed["total_bytes"],
            expiry_ms=renewed["expiry_ms"],
        )

        return {
            "service_id": service_id,
            "sub_link": sub_link,
            **renewed,
        }

    finally:
        await xui.close()

async def create_xui_service_for_order(
    order_id: int,
    telegram_id: int,
    plan_id: int,
    volume_gb: int,
    duration_days: int,
):
    if not XUI_INBOUND_ID:
        raise RuntimeError("XUI_INBOUND_ID not set in .env")

    xui = make_xui_client()

    try:
        service_code, xui_email = await find_available_xui_email(
            xui,
            order_type="buy",
        )

        client = await xui.add_client(
            inbound_id=XUI_INBOUND_ID,
            telegram_id=telegram_id,
            volume_gb=volume_gb,
            duration_days=duration_days,
            email=xui_email,
            comment=f"telegram:{telegram_id} | {service_code}",
        )

        sub_link = build_sub_link(client["sub_id"])

        service_id = await add_service(
            telegram_id=telegram_id,
            plan_id=plan_id,
            order_id=order_id,
            xui_inbound_id=XUI_INBOUND_ID,
            xui_email=client["email"],
            xui_uuid=client["uuid"],
            xui_sub_id=client["sub_id"],
            sub_link=sub_link,
            total_bytes=client["total_bytes"],
            expiry_ms=client["expiry_ms"],
        )

        return {
            "service_id": service_id,
            "sub_link": sub_link,
            **client,
        }

    finally:
        await xui.close()

async def create_xui_test_service_for_order(
    order_id: int,
    telegram_id: int,
    plan_id: int,
    duration_days: int,
):
    if not XUI_INBOUND_ID:
        raise RuntimeError("XUI_INBOUND_ID not set in .env")

    xui = make_xui_client()

    try:
        service_code, xui_email = await find_available_xui_email(
            xui,
            order_type="test",
        )

        test_total_bytes = TEST_VOLUME_MB * 1024 * 1024

        client = await xui.add_client(
            inbound_id=XUI_INBOUND_ID,
            telegram_id=telegram_id,
            volume_gb=None,
            duration_days=duration_days,
            total_bytes=test_total_bytes,
            email=xui_email,
            comment=f"telegram:{telegram_id} | {service_code} | test",
        )

        sub_link = build_sub_link(client["sub_id"])

        service_id = await add_service(
            telegram_id=telegram_id,
            plan_id=plan_id,
            order_id=order_id,
            xui_inbound_id=XUI_INBOUND_ID,
            xui_email=client["email"],
            xui_uuid=client["uuid"],
            xui_sub_id=client["sub_id"],
            sub_link=sub_link,
            total_bytes=client["total_bytes"],
            expiry_ms=client["expiry_ms"],
        )

        return {
            "service_id": service_id,
            "sub_link": sub_link,
            **client,
        }

    finally:
        await xui.close()

@dp.callback_query(F.data.startswith("service_renew:"))
async def service_renew_callback(callback: CallbackQuery):
    service_id = int(callback.data.split(":", 1)[1])

    service = await get_service(
        service_id=service_id,
        telegram_id=callback.from_user.id,
    )

    if not service:
        await callback.answer("سرویس پیدا نشد.", show_alert=True)
        return

    services_status = service[12]

    if services_status != "active":
        await callback.answer("این سرویس فعال نیست.", show_alert=True)
        return

    plans = await get_plans()

    if not plans:
        await callback.answer("فعلاً پلنی برای تمدید ثبت نشده.", show_alert=True)
        return

    rows = []

    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    for plan_id, name, volume_gb, duration_days, price in plans:
        rows.append([
            InlineKeyboardButton(
                text=f"{name} - {price:,} تومان",
                callback_data=f"renew_plan:{service_id}:{plan_id}",
            )
        ])

    rows.append([
        InlineKeyboardButton(
            text="🏠 بازگشت به سرویس",
            callback_data=f"service_detail:{service_id}",
        )
    ])

    await callback.answer()

    await callback.message.edit_text(
        "💊 تمدید سرویس\n\n"
        "یکی از پلن‌های زیر را برای تمدید انتخاب کن:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )

@dp.callback_query(F.data.startswith("renew_plan:"))
async def renew_plan_selected_callback(callback: CallbackQuery, state: FSMContext):
    _, service_id_str, plan_id_str = callback.data.split(":", 2)

    service_id = int(service_id_str)
    plan_id = int(plan_id_str)

    service = await get_service(
        service_id=service_id,
        telegram_id=callback.from_user.id,
    )

    if not service:
        await callback.answer("سرویس پیدا نشد.", show_alert=True)
        return

    plan = await get_plan(plan_id)

    if not plan:
        await callback.answer("پلن پیدا نشد.", show_alert=True)
        return

    plan_id, name, volume_gb, duration_days, price = plan

    order_id = await create_order(
        telegram_id=callback.from_user.id,
        plan_id=plan_id,
        amount=price,
        order_type="renew",
        service_id=service_id,
    )

    await state.set_state(OrderStates.waiting_for_receipt)
    await state.update_data(order_id=order_id)

    await callback.message.answer(
        f"سفارش شما ثبت شد ✅\n\n"
        f"شماره سرویس: {service_id}\n"
        f"شماره سفارش: {order_id}\n"
        f"⭕️پلن: {name}\n"
        f"⛗حجم: {volume_gb} گیگ\n"
        f"🗓️مدت: {duration_days} روز\n"
        f"💰مبلغ: {price:,} تومان\n\n"
        f"{PAYMENT_CARD_TEXT}\n\n"
        "بعد از پرداخت، عکس فیش یا فایل رسید را همینجا ارسال کن."
    )

    await callback.answer()

@dp.callback_query(F.data.startswith("admin_approve_receipt:"))
async def admin_approve_receipt_handler(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    order_id = int(callback.data.split(":", 1)[1])
    order = await get_order(order_id)

    if not order:
        await callback.answer("سفارش پیدا نشد.", show_alert=True)
        return

    (
        order_id,
        telegram_id,
        plan_id,
        status,
        amount,
        order_type,
        receipt_file_id,
        receipt_file_type,
        created_at,
        plan_name,
        volume_gb,
        duration_days,
        order_service_id
    ) = order

    if status != "waiting_admin":
        await callback.answer(
            f"این سفارش قبلاً بررسی شده است: {status}",
            show_alert=True,
        )
        return

    await callback.answer("در حال ساخت سرویس... نتیجه در پیام جدا ارسال می‌شود.")

    await update_order_status(
        order_id=order_id,
        status="processing",
        admin_id=callback.from_user.id,
    )

    try:
        if order_type == "renew":
            if not order_service_id:
                raise RuntimeError("Renew order has no service_id")

            service = await renew_xui_service_for_order(
                order_id=order_id,
                service_id=order_service_id,
                telegram_id=telegram_id,
                plan_id=plan_id,
                volume_gb=volume_gb,
                duration_days=duration_days,
            )

        elif order_type == "test":
            service = await create_xui_test_service_for_order(
                order_id=order_id,
                telegram_id=telegram_id,
                plan_id=plan_id,
                duration_days=duration_days,
            )

        else:
            service = await create_xui_service_for_order(
                order_id=order_id,
                telegram_id=telegram_id,
                plan_id=plan_id,
                volume_gb=volume_gb,
                duration_days=duration_days,
            )

        debug_log("SERVICE CREATED:", service)
    except Exception as e:
        await update_order_status(
            order_id=order_id,
            status="xui_or_db_error",
            admin_id=callback.from_user.id,
        )

        await bot.send_message(
            chat_id=telegram_id,
            text=(
                "پرداخت شما تأیید شد ✅\n"
                "اما هنگام ساخت یا ذخیره سرویس خطایی رخ داد.\n"
                "پشتیبانی به‌زودی بررسی می‌کند."
            ),
        )

        await callback.message.answer(
            "خطا در ساخت یا ذخیره سرویس ❌\n\n"
            f"شماره سفارش: {order_id}\n"
            f"نوع خطا:\n{type(e).__name__}\n\n"
            f"جزئیات:\n{repr(e)}"
        )

        try:
            await callback.message.edit_caption(
                caption=(
                    "⚠️ فیش تأیید شد اما ساخت/ذخیره سرویس خطا داد\n\n"
                    f"شماره سفارش: {order_id}\n"
                    f"پلن: {plan_name}\n"
                    f"مبلغ: {amount:,} تومان\n"
                    f"خطا: {type(e).__name__}: {repr(e)}"
                )
            )
        except Exception as edit_error:
            debug_log("EDIT CAPTION ERROR AFTER SERVICE ERROR:", repr(edit_error))

        return

    await update_order_status(
        order_id=order_id,
        status="approved",
        admin_id=callback.from_user.id,
    )

    if order_type == "renew":
        action_text = "تمدید شد"
    elif order_type == "test":
        action_text = "فعال شد"
    else:
        action_text = "ساخته شد"
        
    try:
        await bot.send_message(
            chat_id=telegram_id,
            text=(
                "پرداخت شما تأیید شد ✅\n\n"
                f"شماره سفارش: {order_id}\n"
                f"پلن: {plan_name}\n\n"
                f"سرویس شما {action_text} ✅\n\n"
                f"لینک ساب شما:\n{service['sub_link']}"
            ),
        )
    except Exception as e:
        debug_log("SEND USER MESSAGE ERROR:", repr(e))
        await callback.message.answer(
            "سرویس ساخته شد، اما ارسال پیام به کاربر خطا داد ⚠️\n\n"
            f"شماره سفارش: {order_id}\n"
            f"لینک ساب:\n{service['sub_link']}\n\n"
            f"خطا: {repr(e)}"
        )

    try:
        await callback.message.edit_caption(
            caption=(
                f"✅ فیش تأیید شد و سرویس {action_text}\n\n"
                f"شماره سفارش: {order_id}\n"
                f"پلن: {plan_name}\n"
                f"مبلغ: {amount:,} تومان\n"
                f"تأییدکننده: {callback.from_user.id}"
            )
        )
    except Exception as e:
        debug_log("EDIT CAPTION SUCCESS ERROR:", repr(e))
        await callback.message.answer(
            "سرویس ساخته شد ✅\n"
            "اما ویرایش پیام فیش در پنل ادمین انجام نشد."
        )


@dp.callback_query(F.data.startswith("admin_reject_receipt:"))
async def admin_reject_receipt_handler(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("شما دسترسی ادمین ندارید.", show_alert=True)
        return

    order_id = int(callback.data.split(":", 1)[1])
    order = await get_order(order_id)

    if not order:
        await callback.answer("سفارش پیدا نشد.", show_alert=True)
        return

    (
        order_id,
        telegram_id,
        plan_id,
        status,
        amount,
        order_type,
        receipt_file_id,
        receipt_file_type,
        created_at,
        plan_name,
        volume_gb,
        duration_days,
        order_service_id
    ) = order

    if status != "waiting_admin":
        await callback.answer(f"این سفارش قبلاً بررسی شده است: {status}", show_alert=True)
        return

    await update_order_status(
        order_id=order_id,
        status="rejected",
        admin_id=callback.from_user.id,
    )

    await bot.send_message(
        chat_id=telegram_id,
        text=(
            "فیش پرداخت شما رد شد ❌\n\n"
            f"شماره سفارش: {order_id}\n"
            "اگر فکر می‌کنی اشتباهی رخ داده، به پشتیبانی پیام بده."
        ),
    )

    await callback.message.edit_caption(
        caption=(
            "❌ فیش رد شد\n\n"
            f"شماره سفارش: {order_id}\n"
            f"پلن: {plan_name}\n"
            f"مبلغ: {amount:,} تومان\n"
            f"بررسی‌کننده: {callback.from_user.id}"
        )
    )

    await callback.answer("فیش رد شد.")

@dp.message(F.text == "📦 سرویس‌های من")
async def my_services_handler(message: Message):
    if not await require_join(message):
        return

    services = await get_user_services(message.from_user.id)

    if not services:
        await message.answer("هنوز سرویس فعالی نداری.")
        return

    await message.answer(
        "سرویس‌های شما:\n"
        "یکی از سرویس‌ها را انتخاب کن:",
        reply_markup=user_services_keyboard(services),
    )

@dp.callback_query(F.data.startswith("service_detail:"))
async def service_detail_callback(callback: CallbackQuery):
    service_id = int(callback.data.split(":", 1)[1])

    await callback.answer("در حال دریافت اطلاعات سرویس...")

    await show_service_detail(
        callback=callback,
        service_id=service_id,
        edit_message=True,
    )

@dp.callback_query(F.data.startswith("service_refresh:"))
async def service_refresh_callback(callback: CallbackQuery):
    service_id = int(callback.data.split(":", 1)[1])

    await callback.answer("اطلاعات در حال بروزرسانی است...")

    await show_service_detail(
        callback=callback,
        service_id=service_id,
        edit_message=True,
    )

@dp.callback_query(F.data == "services_back")
async def services_back_callback(callback: CallbackQuery):
    services = await get_user_services(callback.from_user.id)

    if not services:
        await callback.answer("سرویس فعالی نداری.", show_alert=True)
        try:
            await callback.message.edit_text("هنوز سرویس فعالی نداری.")
        except Exception:
            await callback.message.answer("هنوز سرویس فعالی نداری.")
        return

    await callback.answer()

    try:
        await callback.message.edit_text(
            "سرویس‌های شما:\n"
            "یکی از سرویس‌ها را انتخاب کن:",
            reply_markup=user_services_keyboard(services),
        )
    except Exception:
        await callback.message.answer(
            "سرویس‌های شما:\n"
            "یکی از سرویس‌ها را انتخاب کن:",
            reply_markup=user_services_keyboard(services),
        )

@dp.message(F.text == "☎️ پشتیبانی")
async def support_handler(message: Message):
    if not await require_join(message):
        return

    await message.answer("برای پشتیبانی به ادمین پیام بده.\n@v2ray_conf_melli")

@dp.callback_query(F.data.startswith("service_config:"))
async def service_config_callback(callback: CallbackQuery):
    service_id = int(callback.data.split(":", 1)[1])

    service = await get_service(
        service_id=service_id,
        telegram_id=callback.from_user.id,
    )

    if not service:
        await callback.answer("سرویس پیدا نشد.", show_alert=True)
        return

    (
        service_id,
        telegram_id,
        plan_id,
        plan_name,
        order_id,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    if status != "active":
        await callback.answer("این سرویس فعال نیست.", show_alert=True)
        return

    await callback.answer("در حال ساخت کانفیگ...")

    try:
        inbound = await get_inbound_by_id(xui_inbound_id)

        config_link = build_vless_link_from_inbound(
            inbound=inbound,
            uuid=xui_uuid,
            email=xui_email,
        )

    except Exception as e:
        await callback.message.answer(
            "خطا در ساخت کانفیگ مستقیم ❌\n\n"
            f"{type(e).__name__}: {e}\n\n"
            "می‌تونی فعلاً از گزینه «دریافت لینک اشتراک» استفاده کنی."
        )
        return

    await callback.message.answer(
        "📗 کانفیگ مستقیم سرویس شما:\n\n"
        f"{config_link}\n\n"
        "این لینک را داخل V2Box، Hiddify، Streisand یا Nekobox وارد کن."
    )

@dp.callback_query(F.data.startswith("service_sub:"))
async def service_sub_callback(callback: CallbackQuery):
    service_id = int(callback.data.split(":", 1)[1])

    service = await get_service(
        service_id=service_id,
        telegram_id=callback.from_user.id,
    )

    if not service:
        await callback.answer("سرویس پیدا نشد.", show_alert=True)
        return

    (
        service_id,
        telegram_id,
        plan_id,
        plan_name,
        order_id,
        xui_inbound_id,
        xui_email,
        xui_uuid,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) = service

    if status != "active":
        await callback.answer("این سرویس فعال نیست.", show_alert=True)
        return

    await callback.answer("لینک اشتراک ارسال شد ✅")

    await callback.message.answer(
        "🔗 لینک اشتراک شما:\n\n"
        f"{sub_link}"
    )

async def main():
    await init_db()
    await seed_plans()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())