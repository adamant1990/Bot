import logging
import os
from datetime import datetime

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from db import Database

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger(__name__)

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is required in environment")

BOT_MODE = os.getenv("BOT_MODE", "polling").lower()
WEBHOOK_URL = os.getenv("WEBHOOK_URL")
WEBHOOK_PATH = os.getenv("WEBHOOK_PATH", "/telegram/webhook")
PORT = int(os.getenv("PORT", "8080"))

db = Database(os.getenv("DB_PATH", "bot.db"))


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🚗 Создать поездку", callback_data="menu:create_trip")],
            [InlineKeyboardButton("🔍 Найти поездку", callback_data="menu:find_trip")],
            [InlineKeyboardButton("📋 Мои бронирования / Мои поездки", callback_data="menu:my")],
            [InlineKeyboardButton("⭐ Профиль и рейтинг", callback_data="menu:profile")],
            [InlineKeyboardButton("🔔 Подписки на маршруты", callback_data="menu:subs")],
        ]
    )


def set_state(context: ContextTypes.DEFAULT_TYPE, state: str, data: dict | None = None):
    context.user_data["state"] = state
    context.user_data["draft"] = data or {}


def clear_state(context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    context.user_data.pop("draft", None)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db.ensure_user(user.id, user.username, user.first_name)
    clear_state(context)
    text = (
        "Привет! Я бот для поиска попутчиков.\n"
        "Можно быть и водителем, и пассажиром — просто выбери действие ниже."
    )
    if update.message:
        await update.message.reply_text(text, reply_markup=main_menu())
    else:
        await update.callback_query.edit_message_text(text, reply_markup=main_menu())


async def menu_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    db.ensure_user(user.id, user.username, user.first_name)

    action = query.data.split(":", 1)[1]
    if action == "create_trip":
        set_state(context, "trip_from")
        await query.edit_message_text("Шаг 1/6. Введите город отправления:")
        return

    if action == "find_trip":
        keyboard = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("По городу отправления", callback_data="search:city")],
                [InlineKeyboardButton("По маршруту", callback_data="search:route")],
                [InlineKeyboardButton("⬅️ Назад", callback_data="go:menu")],
            ]
        )
        await query.edit_message_text("Выберите режим поиска:", reply_markup=keyboard)
        return

    if action == "my":
        uid = db.get_user(user.id)["id"]
        bookings = db.get_user_bookings(uid)
        trips = db.get_user_trips(uid)
        lines = ["📋 Ваши данные:\n"]
        lines.append("Как пассажир:")
        if bookings:
            for b in bookings[:10]:
                lines.append(f"- #{b['id']} {b['from_city']}→{b['to_city']} [{b['status']}]")
        else:
            lines.append("- Пока нет бронирований")
        lines.append("\nКак водитель:")
        if trips:
            for t in trips[:10]:
                lines.append(f"- Trip #{t['id']} {t['from_city']}→{t['to_city']} [{t['status']}] места:{t['seats_available']}")
        else:
            lines.append("- Пока нет поездок")

        buttons = [[InlineKeyboardButton("⬅️ Назад", callback_data="go:menu")]]
        if trips:
            buttons.insert(0, [InlineKeyboardButton("✅ Завершить поездку", callback_data=f"tripcomplete:{trips[0]['id']}")])
        await query.edit_message_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))
        return

    if action == "profile":
        u = db.get_user(user.id)
        r = db.user_rating(u["id"])
        text = (
            f"⭐ Профиль\n"
            f"Имя: {u['first_name'] or '-'}\n"
            f"Возраст: {u['age'] or '-'}\n"
            f"О себе: {u['bio'] or '-'}\n"
            f"Рейтинг: {round(r['avg_rating'], 2)} ({r['cnt']} оценок)\n\n"
            "Чтобы обновить профиль, отправьте: age:<число> bio:<текст>"
        )
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Назад", callback_data="go:menu")]]))
        return

    if action == "subs":
        uid = db.get_user(user.id)["id"]
        subs = db.get_subscriptions(uid)
        lines = ["🔔 Подписки:"]
        if subs:
            for s in subs:
                lines.append(f"- {s['from_city']} → {s['to_city']}")
        else:
            lines.append("- Нет активных подписок")
        lines.append("\nДобавить подписку: нажмите кнопку ниже")
        kb = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("➕ Создать подписку", callback_data="sub:new")],
                [InlineKeyboardButton("⬅️ Назад", callback_data="go:menu")],
            ]
        )
        await query.edit_message_text("\n".join(lines), reply_markup=kb)


async def nav_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data == "go:menu":
        clear_state(context)
        await start(update, context)


async def search_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    mode = q.data.split(":", 1)[1]
    if mode == "city":
        set_state(context, "search_city")
        await q.edit_message_text("Введите город отправления:")
    else:
        set_state(context, "search_route_from")
        await q.edit_message_text("Поиск по маршруту. Введите город отправления:")


async def sub_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    set_state(context, "sub_from")
    await q.edit_message_text("Подписка: введите город отправления:")


def trip_card(trip) -> str:
    return (
        f"🚘 Trip #{trip['id']}\n"
        f"{trip['from_city']} → {trip['to_city']}\n"
        f"🕒 {trip['departure_at']}\n"
        f"💵 {trip['price_per_seat']} за место\n"
        f"💺 Свободно: {trip['seats_available']}\n"
        f"⭐ Водитель: {trip['driver_name'] or 'Без имени'} | {round(trip['driver_rating'], 2)} ({trip['rating_count']})"
    )


async def booking_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, action, booking_id = q.data.split(":")
    booking_id = int(booking_id)
    booking = db.get_booking(booking_id)
    if not booking:
        await q.edit_message_text("Заявка не найдена.")
        return
    trip = db.get_trip(booking["trip_id"])

    actor = db.get_user(update.effective_user.id)
    if not actor or actor["id"] != trip["driver_id"]:
        await q.answer("Только водитель может выполнить это действие", show_alert=True)
        return

    ok = db.respond_booking(booking_id, action)
    if not ok:
        await q.edit_message_text("Невозможно обработать заявку (возможно, уже обработана или мест недостаточно).")
        return

    passenger = db.get_user_by_id(booking["passenger_id"])
    status_text = "принята ✅" if action == "accept" else "отклонена ❌"
    await q.edit_message_text(f"Заявка #{booking_id} {status_text}")
    await context.bot.send_message(
        chat_id=passenger["telegram_id"],
        text=f"Ваша заявка #{booking_id} на поездку #{trip['id']} {status_text}",
    )


async def book_trip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, trip_id = q.data.split(":")
    trip_id = int(trip_id)
    trip = db.get_trip(trip_id)
    user = db.get_user(update.effective_user.id)
    if not trip or not user:
        await q.edit_message_text("Поездка не найдена.")
        return
    if trip["driver_id"] == user["id"]:
        await q.answer("Нельзя бронировать свою поездку", show_alert=True)
        return

    booking_id = db.create_booking(trip_id, user["id"], seats=1)
    if not booking_id:
        await q.answer("У вас уже есть активная заявка по этой поездке", show_alert=True)
        return

    driver = db.get_user_by_id(trip["driver_id"])
    rating = db.user_rating(user["id"])
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("✅ Принять", callback_data=f"booking:accept:{booking_id}"), InlineKeyboardButton("❌ Отклонить", callback_data=f"booking:reject:{booking_id}")]]
    )
    await context.bot.send_message(
        chat_id=driver["telegram_id"],
        text=(
            f"Новая заявка #{booking_id} на вашу поездку #{trip_id}\n"
            f"Пассажир: {user['first_name'] or '-'}\n"
            f"Рейтинг пассажира: {round(rating['avg_rating'], 2)} ({rating['cnt']})"
        ),
        reply_markup=kb,
    )
    await q.edit_message_text(f"Запрос отправлен водителю. Номер заявки: #{booking_id}")


async def complete_trip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, tid = q.data.split(":")
    trip_id = int(tid)
    trip = db.get_trip(trip_id)
    actor = db.get_user(update.effective_user.id)
    if not trip or not actor or trip["driver_id"] != actor["id"]:
        await q.answer("Недостаточно прав", show_alert=True)
        return
    if not db.complete_trip(trip_id):
        await q.edit_message_text("Поездка уже завершена или недоступна")
        return

    bookings = db.get_trip_bookings(trip_id)
    for b in bookings:
        if b["status"] == "accepted":
            kb = InlineKeyboardMarkup(
                [[InlineKeyboardButton("⭐ Оценить водителя: 5", callback_data=f"rate:{trip_id}:{b['passenger_id']}:{trip['driver_id']}:5")]]
            )
            await context.bot.send_message(chat_id=b["telegram_id"], text=f"Поездка #{trip_id} завершена. Оцените водителя.", reply_markup=kb)
    await q.edit_message_text("Поездка завершена. Пассажирам отправлен запрос оценки.")


async def rate_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, trip_id, from_id, to_id, score = q.data.split(":")
    actor = db.get_user(update.effective_user.id)
    if not actor or actor["id"] != int(from_id):
        await q.answer("Нельзя оценить от чужого имени", show_alert=True)
        return
    ok = db.add_rating(int(trip_id), int(from_id), int(to_id), int(score), None)
    if ok:
        await q.edit_message_text("Спасибо! Оценка сохранена ⭐")
    else:
        await q.edit_message_text("Оценка уже была отправлена ранее.")


async def message_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db.ensure_user(user.id, user.username, user.first_name)
    txt = (update.message.text or "").strip()

    if txt.lower().startswith("age:") and "bio:" in txt.lower():
        try:
            before, bio = txt.split("bio:", maxsplit=1)
            age = int(before.split(":", maxsplit=1)[1].strip())
            db.update_profile(user.id, age=age, bio=bio.strip())
            await update.message.reply_text("Профиль обновлен ✅", reply_markup=main_menu())
            return
        except Exception:
            await update.message.reply_text("Формат: age:<число> bio:<текст>")
            return

    state = context.user_data.get("state")
    draft = context.user_data.get("draft", {})

    if state == "trip_from":
        draft["from_city"] = txt
        set_state(context, "trip_to", draft)
        await update.message.reply_text("Шаг 2/6. Введите город назначения:")
        return

    if state == "trip_to":
        draft["to_city"] = txt
        set_state(context, "trip_time", draft)
        await update.message.reply_text("Шаг 3/6. Введите дату и время (YYYY-MM-DD HH:MM):")
        return

    if state == "trip_time":
        try:
            dt = datetime.strptime(txt, "%Y-%m-%d %H:%M")
            if dt < datetime.now():
                await update.message.reply_text("Дата в прошлом. Введите корректную дату:")
                return
        except ValueError:
            await update.message.reply_text("Неверный формат. Пример: 2026-05-01 18:30")
            return
        draft["departure_at"] = txt
        set_state(context, "trip_price", draft)
        await update.message.reply_text("Шаг 4/6. Цена за место:")
        return

    if state == "trip_price":
        try:
            draft["price_per_seat"] = float(txt.replace(",", "."))
        except ValueError:
            await update.message.reply_text("Введите число, например 500")
            return
        set_state(context, "trip_seats", draft)
        await update.message.reply_text("Шаг 5/6. Количество мест:")
        return

    if state == "trip_seats":
        try:
            seats = int(txt)
            if seats < 1 or seats > 8:
                raise ValueError
            draft["seats_total"] = seats
        except ValueError:
            await update.message.reply_text("Введите число от 1 до 8")
            return
        set_state(context, "trip_comment", draft)
        await update.message.reply_text("Шаг 6/6. Комментарий (или '-' чтобы пропустить):")
        return

    if state == "trip_comment":
        draft["comment"] = None if txt == "-" else txt
        uid = db.get_user(user.id)["id"]
        trip_id = db.create_trip(uid, draft)
        clear_state(context)
        await update.message.reply_text(f"Поездка опубликована ✅ ID: #{trip_id}", reply_markup=main_menu())

        subs = db.subscribers_for_trip(draft["from_city"], draft["to_city"])
        for s in subs:
            if s["telegram_id"] != user.id:
                kb = InlineKeyboardMarkup([[InlineKeyboardButton("Открыть поездку", callback_data=f"tripbook:{trip_id}")]])
                await context.bot.send_message(
                    chat_id=s["telegram_id"],
                    text=f"Новая поездка по вашей подписке: {draft['from_city']} → {draft['to_city']}",
                    reply_markup=kb,
                )
        return

    if state == "search_city":
        trips = db.search_trips(txt)
        clear_state(context)
        if not trips:
            await update.message.reply_text("Поездки не найдены", reply_markup=main_menu())
            return
        for t in trips[:10]:
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("Забронировать место", callback_data=f"tripbook:{t['id']}")]])
            await update.message.reply_text(trip_card(t), reply_markup=kb)
        await update.message.reply_text("Конец списка", reply_markup=main_menu())
        return

    if state == "search_route_from":
        draft["from_city"] = txt
        set_state(context, "search_route_to", draft)
        await update.message.reply_text("Введите город назначения:")
        return

    if state == "search_route_to":
        from_city = draft.get("from_city")
        trips = db.search_trips(from_city, txt)
        clear_state(context)
        if not trips:
            await update.message.reply_text("Поездки не найдены", reply_markup=main_menu())
            return
        for t in trips[:10]:
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("Забронировать место", callback_data=f"tripbook:{t['id']}")]])
            await update.message.reply_text(trip_card(t), reply_markup=kb)
        await update.message.reply_text("Конец списка", reply_markup=main_menu())
        return

    if state == "sub_from":
        draft["from_city"] = txt
        set_state(context, "sub_to", draft)
        await update.message.reply_text("Введите город назначения для подписки:")
        return

    if state == "sub_to":
        uid = db.get_user(user.id)["id"]
        db.add_subscription(uid, draft["from_city"], txt)
        clear_state(context)
        await update.message.reply_text("Подписка сохранена ✅", reply_markup=main_menu())
        return

    await update.message.reply_text("Используйте меню ниже 👇", reply_markup=main_menu())


async def health(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("ok")


def build_app() -> Application:
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("health", health))
    app.add_handler(CallbackQueryHandler(menu_router, pattern=r"^menu:"))
    app.add_handler(CallbackQueryHandler(nav_router, pattern=r"^go:"))
    app.add_handler(CallbackQueryHandler(search_router, pattern=r"^search:"))
    app.add_handler(CallbackQueryHandler(sub_router, pattern=r"^sub:new$"))
    app.add_handler(CallbackQueryHandler(booking_router, pattern=r"^booking:(accept|reject):"))
    app.add_handler(CallbackQueryHandler(book_trip, pattern=r"^tripbook:"))
    app.add_handler(CallbackQueryHandler(complete_trip, pattern=r"^tripcomplete:"))
    app.add_handler(CallbackQueryHandler(rate_router, pattern=r"^rate:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_router))
    return app


if __name__ == "__main__":
    app = build_app()
    if BOT_MODE == "webhook":
        if not WEBHOOK_URL:
            raise RuntimeError("WEBHOOK_URL is required for webhook mode")
        log.info("Bot started in webhook mode on port %s", PORT)
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path=WEBHOOK_PATH,
            webhook_url=f"{WEBHOOK_URL}{WEBHOOK_PATH}",
            drop_pending_updates=True,
            close_loop=False,
        )
    else:
        log.info("Bot started in polling mode")
        app.run_polling(drop_pending_updates=True, close_loop=False)
