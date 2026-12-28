from telebot.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from bot_app.core import bot, logger
from bot_app.models import User
from bot_app.utils.broadcast import (
    get_admin_users,
    get_broadcast_recipients,
    send_test_to_admins,
    broadcast_to_users,
)

# Временное хранилище: admin_telegram_id -> текст рассылки
_pending_broadcasts: dict[int, str] = {}


def is_admin(message: Message) -> bool:
    """Проверка: отправитель — админ (is_staff=True)."""
    return User.objects.filter(
        telegram_id=message.from_user.id, is_staff=True
    ).exists()


@bot.message_handler(commands=["broadcast"], func=is_admin)
def cmd_broadcast(message: Message):
    """
    Использование:
        /broadcast Текст сообщения
    """
    text = message.text.partition(" ")[2].strip()
    if not text:
        bot.reply_to(
            message,
            "❌ Использование: `/broadcast Текст сообщения`",
            parse_mode="Markdown",
        )
        return

    # 1. Тестовая отправка админам (is_staff=True)
    if not send_test_to_admins(text, parse_mode=None):
        bot.reply_to(message, "❌ Не удалось отправить тест админу. Проверь логи.")
        return

    # 2. Считаем получателей (админы уже исключены)
    recipients_count = get_broadcast_recipients().count()

    # 3. Сохраняем текст и показываем кнопки подтверждения
    admin_id = message.from_user.id
    _pending_broadcasts[admin_id] = text

    keyboard = InlineKeyboardMarkup()
    keyboard.add(
        InlineKeyboardButton(
            f"✅ Отправить всем ({recipients_count})",
            callback_data="broadcast_confirm",
        ),
        InlineKeyboardButton("❌ Отмена", callback_data="broadcast_cancel"),
    )

    bot.send_message(
        admin_id,
        f"👆 Это тестовая отправка.\n\n"
        f"Получателей (с заполненным именем и полом, без админов): *{recipients_count}*.\n"
        f"Подтверди рассылку:",
        reply_markup=keyboard,
        parse_mode="Markdown",
    )


@bot.callback_query_handler(
    func=lambda call: call.data in ("broadcast_confirm", "broadcast_cancel")
)
def cb_broadcast_decision(call: CallbackQuery):
    admin_id = call.from_user.id

    # Проверка, что нажал именно админ
    if not User.objects.filter(telegram_id=admin_id, is_staff=True).exists():
        bot.answer_callback_query(call.id, "⛔ Нет доступа")
        return

    text = _pending_broadcasts.pop(admin_id, None)
    if text is None:
        bot.answer_callback_query(call.id, "⌛ Черновик не найден или уже отправлен")
        bot.edit_message_reply_markup(
            call.message.chat.id, call.message.message_id, reply_markup=None
        )
        return

    if call.data == "broadcast_cancel":
        bot.answer_callback_query(call.id, "Отменено")
        bot.edit_message_text(
            "❌ Рассылка отменена.",
            call.message.chat.id,
            call.message.message_id,
        )
        return

    # Подтверждено — рассылаем
    bot.answer_callback_query(call.id, "Рассылаю…")
    bot.edit_message_text(
        "📢 Рассылка запущена…",
        call.message.chat.id,
        call.message.message_id,
    )

    stats = broadcast_to_users(text, parse_mode=None)

    bot.send_message(
        admin_id,
        f"✅ Готово\n"
        f"👥 Всего: {stats['total']}\n"
        f"📨 Отправлено: {stats['sent']}\n"
        f"⚠️ Ошибок: {stats['failed']}",
    )
