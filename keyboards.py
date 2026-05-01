from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)


def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="💎 خرید اشتراک"),
                KeyboardButton(text="🔄 تمدید سرویس"),
            ],
            [
                KeyboardButton(text="🎁 اکانت تست"),
                KeyboardButton(text="📦 سرویس‌های من"),
            ],
            [
                KeyboardButton(text="☎️ پشتیبانی"),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder="یکی از گزینه‌ها را انتخاب کن...",
    )


def force_join_keyboard(channel_url: str):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="عضویت در کانال", url=channel_url)],
            [InlineKeyboardButton(text="✅ عضو شدم", callback_data="check_join")],
        ]
    )


def plans_keyboard(plans, action: str = "buy"):
    rows = []

    for plan_id, name, volume_gb, duration_days, price in plans:
        rows.append([
            InlineKeyboardButton(
                text=f"{name} - {price:,} تومان",
                callback_data=f"{action}:{plan_id}",
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_receipt_keyboard(order_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ تأیید فیش",
                    callback_data=f"admin_approve_receipt:{order_id}",
                ),
                InlineKeyboardButton(
                    text="❌ رد فیش",
                    callback_data=f"admin_reject_receipt:{order_id}",
                ),
            ]
        ]
    )

def user_services_keyboard(services):
    rows = []

    for (
        service_id,
        plan_id,
        plan_name,
        xui_email,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) in services:
        display_name = service_display_name(xui_email, service_id)

        rows.append([
            InlineKeyboardButton(
                text=f"📊 {display_name} | {plan_name}",
                callback_data=f"service_detail:{service_id}",
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)

def renew_services_keyboard(services):
    rows = []

    for (
        service_id,
        plan_id,
        plan_name,
        xui_email,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) in services:
        display_name = service_display_name(xui_email, service_id)

        rows.append([
            InlineKeyboardButton(
                text=f"🔄 تمدید {display_name} | {plan_name}",
                callback_data=f"service_renew:{service_id}",
            )
        ])

    rows.append([
        InlineKeyboardButton(
            text="🏠 بازگشت به لیست سرویس‌ها",
            callback_data="services_back",
        )
    ])

    return InlineKeyboardMarkup(inline_keyboard=rows)

def service_display_name(xui_email: str, service_id: int) -> str:
    if xui_email and "-" in xui_email:
        return xui_email.split("-", 1)[0]

    return f"سرویس #{service_id}"

def service_detail_keyboard(service_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="♻️ بروزرسانی اطلاعات",
                    callback_data=f"service_refresh:{service_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📗 دریافت کانفیگ",
                    callback_data=f"service_config:{service_id}",
                ),
                InlineKeyboardButton(
                    text="🔗 دریافت لینک اشتراک",
                    callback_data=f"service_sub:{service_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="💊 تمدید سرویس",
                    callback_data=f"service_renew:{service_id}",
                ),
                InlineKeyboardButton(
                    text="⚙️ تغییر لینک",
                    callback_data=f"service_change_link:{service_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🏠 بازگشت به لیست سرویس ها",
                    callback_data="services_back",
                )
            ],
        ]
    )

def confirm_change_link_keyboard(service_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ بله، تغییر بده",
                    callback_data=f"confirm_change_link:{service_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ انصراف",
                    callback_data=f"service_detail:{service_id}",
                )
            ],
        ]
    )

def admin_panel_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📥 سفارش‌های در انتظار",
                    callback_data="admin_pending_orders",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📦 مدیریت سرویس‌ها",
                    callback_data="admin_service_search",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📊 آمار کلی",
                    callback_data="admin_stats",
                )
            ],
        ]
    )


def admin_orders_keyboard(orders):
    rows = []

    for (
        order_id,
        telegram_id,
        username,
        first_name,
        plan_name,
        amount,
        order_type,
        status,
        created_at,
    ) in orders:
        user_label = f"@{username}" if username else first_name or str(telegram_id)

        rows.append([
            InlineKeyboardButton(
                text=f"#{order_id} | {user_label} | {amount:,} تومان",
                callback_data=f"admin_order_detail:{order_id}",
            )
        ])

    rows.append([
        InlineKeyboardButton(
            text="🔙 بازگشت به پنل ادمین",
            callback_data="admin_back",
        )
    ])

    return InlineKeyboardMarkup(inline_keyboard=rows)

def admin_order_detail_keyboard(order_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ تأیید سفارش",
                    callback_data=f"admin_approve_receipt:{order_id}",
                ),
                InlineKeyboardButton(
                    text="❌ رد سفارش",
                    callback_data=f"admin_reject_receipt:{order_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔙 بازگشت به سفارش‌ها",
                    callback_data="admin_pending_orders",
                )
            ],
        ]
    )

def admin_services_keyboard(services):
    rows = []

    for (
        service_id,
        telegram_id,
        username,
        first_name,
        plan_name,
        xui_email,
        xui_sub_id,
        sub_link,
        total_bytes,
        expiry_ms,
        status,
        created_at,
    ) in services:
        display_name = service_display_name(xui_email, service_id)
        user_label = f"@{username}" if username else first_name or str(telegram_id)

        rows.append([
            InlineKeyboardButton(
                text=f"{display_name} | {user_label} | {status}",
                callback_data=f"admin_service_detail:{service_id}",
            )
        ])

    rows.append([
        InlineKeyboardButton(
            text="🔍 جستجوی جدید",
            callback_data="admin_service_search",
        )
    ])
    rows.append([
        InlineKeyboardButton(
            text="🔙 بازگشت به پنل ادمین",
            callback_data="admin_back",
        )
    ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_service_detail_keyboard(service_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 بروزرسانی اطلاعات",
                    callback_data=f"admin_service_detail:{service_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⛔️ غیرفعال‌سازی",
                    callback_data=f"admin_service_disable:{service_id}",
                ),
                InlineKeyboardButton(
                    text="✅ فعال‌سازی",
                    callback_data=f"admin_service_enable:{service_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⚙️ تغییر لینک",
                    callback_data=f"admin_service_change_link:{service_id}",
                ),
                InlineKeyboardButton(
                    text="🗑 حذف سرویس",
                    callback_data=f"admin_service_delete_confirm:{service_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📗 دریافت کانفیگ",
                    callback_data=f"admin_service_config:{service_id}",
                ),
                InlineKeyboardButton(
                    text="🔗 لینک اشتراک",
                    callback_data=f"admin_service_sub:{service_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔍 جستجوی جدید",
                    callback_data="admin_service_search",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔙 بازگشت به پنل ادمین",
                    callback_data="admin_back",
                )
            ],
        ]
    )

def admin_confirm_delete_service_keyboard(service_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ بله، حذف کن",
                    callback_data=f"admin_service_delete:{service_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ انصراف",
                    callback_data=f"admin_service_detail:{service_id}",
                )
            ],
        ]
    )