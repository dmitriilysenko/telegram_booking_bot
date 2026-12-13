from datetime import datetime, timedelta
from django.utils import timezone
from telebot.types import (
    Message,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)

from bot_app.models import User, Booking, Review, HiddenSlot
from bot_app.core import bot, logger, is_admin
from bot_app.config import WEEKDAY_NAMES, BOOKING_OPEN_HOUR
from bot_app.notifications import _notify_admins_cancellation, _notify_group_cancellation
from bot_app.services.schedule import (
get_week_range, get_slots_for_week,
get_current_week_start, format_schedule_text
)
from bot_app.keyboards import (
    get_navigation_keyboard, get_registration_keyboard, get_registration_text,
    get_return_keyboard, get_profile_keyboard, get_booking_keyboard,
    get_cancel_booking_keyboard
)
from telebot.formatting import escape_markdown


def get_user_by_telegram_id(telegram_id: int):
    """Получает пользователя из БД по telegram_id"""
    return User.objects.filter(telegram_id=telegram_id).first()


def get_user_from_message(message: Message):
    """Получает пользователя из сообщения, если он зарегистрирован"""
    user = get_user_by_telegram_id(message.from_user.id)
    if not user:
        bot.send_message(
            message.chat.id,
            f'❌ Ты не зарегистрирован(а)! Напиши /start'
        )
        return None
    return user

@bot.message_handler(commands=['start'])
def start_command(message: Message):
    user, created = User.objects.get_or_create(
        telegram_id=message.from_user.id,
        defaults={
            'username': message.from_user.username,
            'first_name': message.from_user.first_name,
            'last_name': message.from_user.last_name,
            'display_name': message.from_user.first_name,
        }
    )
    if created:
        if User.objects.filter(display_name=user.display_name).exclude(pk=user.pk).exists():
            user.display_name = f'{user.display_name} ({user.telegram_id})'
            user.save(update_fields=('display_name',))
        logger.info(f'Новый пользователь: {user}')
        for staff in User.objects.filter(is_staff=True):
            try:
                bot.send_message(
                    staff.telegram_id,
                    get_registration_text(user),
                    reply_markup=get_registration_keyboard(user),
                )
            except Exception as e:
                logger.error(f'Уведомление админу: {e}')
        text = (
            f'👋 Привет, {user.first_name}!\n'
            'Ты зарегистрирован(а). Используй кнопки ниже:'
        )
    else:
        text = f'👋 С возвращением, {user.display_name}!'
    bot.send_message(message.chat.id, text, reply_markup=get_navigation_keyboard())

@bot.message_handler(commands=['profile'])
def profile_command(message: Message):
    user = get_user_from_message(message)
    if not user:
        return
    if user.is_trainer:
        status = 'Тренер'
    else:
        status = (
            'Стрелок IPSC и PCP' if user.is_airsoft_member else 'Стрелок PCP')
    text = (
        f'👤 *Личный кабинет*\n\n'
        f'Имя: {escape_markdown(user.display_name)}\n'
        f'Username: @{escape_markdown(user.username or "—")}\n'
        f'Статус: {status}\n'
        f'Airsoft: {"✅" if user.is_airsoft_member else "❌"}\n'
        f'Пол: {"👦" if user.gender == "M" else "👧" if user.gender == "F" else "—"}\n'
    )
    keyboard = get_profile_keyboard()
    bot.send_message(message.chat.id, text, parse_mode='Markdown', reply_markup=keyboard)

@bot.message_handler(commands=['reviews'])
def reviews_command(message: Message):
    user = get_user_from_message(message)
    if not user or not is_admin(user):
        bot.send_message(message.chat.id, '❌ Нет доступа')
        return
    reviews = Review.objects.filter(is_active=True).select_related('user')[:20]
    if not reviews:
        bot.send_message(message.chat.id, 'Отзывов нет')
        return
    text = '\n\n'.join(
        f'👤 {r.user.display_name} ({r.created_at:%d.%m %H:%M}):\n{r.text}'
        for r in reviews
    )
    keyboard = get_return_keyboard()
    bot.send_message(message.chat.id, text, reply_markup=keyboard)

@bot.message_handler(commands=['main'])
def main_command(message: Message):
    """Показывает список доступных команд"""
    text = f"""
Доступные команды:

/start — регистрация в системе
/schedule — посмотреть расписание
/book — записаться на занятие
/my_bookings — мои записи
/cancel — быстрая отмена последней записи
/main — эта справка

Правила записи:
  • Количество мест: 2 человека на интервал
  • Запись открывается в понедельник в {BOOKING_OPEN_HOUR}:00
  • Нельзя записаться на прошлое
  • 1 запись в день
  • 3 записи в неделю
"""
    keyboard = get_navigation_keyboard()
    bot.send_message(
        message.chat.id,
        text,
        reply_markup=keyboard
    )

@bot.message_handler(commands=['schedule'])
def schedule_command(message: Message):
    week_start = get_current_week_start()
    week_range = get_week_range(week_start)

    slots = get_slots_for_week(week_start, show_past=False)

    if not slots:
        text = (
            f"📅 На неделе {week_range} больше нет доступных интервалов.\n\n"
            f"Следующая неделя откроется в понедельник в {BOOKING_OPEN_HOUR}:00."
        )
        keyboard = get_return_keyboard()
        bot.send_message(message.chat.id, text, reply_markup=keyboard)
        return
    week_full = all(s['is_full'] for s in slots)

    text = format_schedule_text(week_start=week_start, show_past=False)

    # Информация о времени открытия записи
    monday_open = timezone.make_aware(
        datetime.combine(week_start, datetime.min.time()).replace(
            hour=BOOKING_OPEN_HOUR, minute=0
        )
    )
    now = timezone.localtime(timezone.now())
    if now < monday_open:
        text += f"\n⏳ Запись откроется в *понедельник в {BOOKING_OPEN_HOUR}:00*"
    else:
        text += "\n✅ Запись открыта!" if not week_full else 'Мест больше нет...'

    keyboard = InlineKeyboardMarkup(row_width=2)
    keyboard.add(
        InlineKeyboardButton("📝 Записаться", callback_data="book"),
        InlineKeyboardButton("📋 Мои записи", callback_data="nav_my_bookings"),
    )
    keyboard.add(InlineKeyboardButton("🏠 Главное меню", callback_data="nav_main"))

    bot.send_message(
        message.chat.id, text, parse_mode="Markdown", reply_markup=keyboard,
    )


@bot.message_handler(commands=['book'])
def book_command(message: Message):
    """Начинает процесс записи — показывает доступные интервалы"""
    user = get_user_from_message(message)
    if not user:
        return

    if user.gender not in ('M', 'F'):
        bot.send_message(
            message.chat.id,
            '❌ Запись доступна только участникам секции.\n'
            'Обратитесь к администратору, чтобы он назначил вам группу.',
            reply_markup=get_navigation_keyboard(),
        )
        return

    week_start = get_current_week_start()
    week_range = get_week_range(week_start)
    slots = get_slots_for_week(week_start, show_past=False)

    # Проверка: можно ли записываться (после BOOKING_OPEN_HOUR понедельника)
    monday_open = timezone.make_aware(
        datetime.combine(week_start, datetime.min.time()).replace(
            hour=BOOKING_OPEN_HOUR, minute=0
        )
    )
    now = timezone.localtime(timezone.now())

    if now < monday_open:
        time_left = monday_open - now
        hours = time_left.seconds // 3600
        minutes = (time_left.seconds % 3600) // 60

        text = (
            f"⏳ Запись на неделю {week_range} откроется в *понедельник в {BOOKING_OPEN_HOUR}:00*!\n\n"
            f"Осталось: {hours} ч {minutes} мин\n\n"
            f"📅 Следующая неделя откроется: {week_start.strftime('%d.%m')} в {BOOKING_OPEN_HOUR}:00"
        )
        keyboard = get_return_keyboard()
        bot.send_message(
            message.chat.id,
            text,
            reply_markup=keyboard,
            parse_mode="Markdown"
        )
        return

    available = [s for s in slots if s['is_available']]

    today = timezone.localdate()
    if today.weekday() >= 5:
        text = f"😴 В выходные записи нет."
        keyboard = get_return_keyboard()
        bot.send_message(
            message.chat.id,
            text,
            reply_markup=keyboard
        )
        return

    if not available:
        text = f"😞 На неделе {week_range} нет свободных мест."
        keyboard = get_return_keyboard()
        bot.send_message(
            message.chat.id,
            text,
            reply_markup=keyboard
        )
        return

    keyboard = InlineKeyboardMarkup(row_width=2)

    for slot in available:
        date_str = slot['date'].strftime('%Y%m%d')
        time_str = slot['time'].strftime('%H%M')
        callback_data = f"book_{date_str}_{time_str}"

        places_word = 'место' if slot['free_places'] == 1 else 'места'
        button_text = (
            f"{slot['day_name_short']} {slot['time'].strftime('%H:%M')} "
            f"({slot['free_places']} {places_word})"
        )
        keyboard.add(InlineKeyboardButton(button_text, callback_data=callback_data))

    keyboard.add(
        InlineKeyboardButton("❌ Отмена", callback_data="cancel_book"),
        InlineKeyboardButton("📋 Мои записи", callback_data="nav_my_bookings")
    )

    bot.send_message(
        message.chat.id,
        f"📝 Выбери интервал для записи на неделю {week_range}:",
        reply_markup=keyboard
    )

@bot.message_handler(commands=['my_bookings'])
def my_bookings_command(message: Message):
    """Показывает активные записи пользователя на текущую неделю"""
    user = get_user_from_message(message)
    if not user:
        return

    # Получаем начало и конец текущей недели
    week_start = get_current_week_start()
    week_end = week_start + timedelta(days=6)

    # Фильтруем: только активные и только на текущей неделе
    bookings = Booking.objects.filter(
        user=user,
        is_active=True,
        date__gte=week_start,
        date__lte=week_end
    ).order_by('date', 'time')

    if not bookings:
        text = '📭 У тебя нет активных записей на текущую неделю.'
        keyboard = get_return_keyboard()
        bot.send_message(message.chat.id, text, reply_markup=keyboard)
        return

    text = f"📋 Твои записи на неделю {get_week_range(week_start)}:\n\n"
    for booking in bookings:
        day_name = WEEKDAY_NAMES[booking.date.weekday()]
        text += (
            f"• {day_name} {booking.date.strftime('%d.%m')} — "
            f"{booking.time.strftime('%H:%M')}\n"
        )

    keyboard = get_booking_keyboard()
    bot.send_message(
        message.chat.id,
        text,
        reply_markup=keyboard
    )


@bot.message_handler(commands=['cancel'])
def cancel_command(message: Message):
    """Быстрая отмена последней записи на текущей неделе"""
    user = get_user_from_message(message)
    if not user:
        return

    week_start = get_current_week_start()
    week_end = week_start + timedelta(days=6)

    booking = Booking.objects.filter(
        user=user,
        is_active=True,
        date__gte=week_start,
        date__lte=week_end
    ).order_by('-created_at').first()

    if not booking:
        kb = InlineKeyboardMarkup(row_width=2)
        kb.add(
            InlineKeyboardButton('📝 Записаться', callback_data='book'),
            InlineKeyboardButton('📅 Расписание', callback_data='nav_schedule'),
        )
        bot.send_message(
            message.chat.id,
            '📭 У тебя нет активных записей на текущую неделю.',
            reply_markup=kb,
        )
        return
    dt = booking.date
    book_time = booking.time

    booking.is_active = False
    booking.save()
    logger.info(f"Отменена запись: {booking}")

    _notify_admins_cancellation(user, dt, book_time)
    _notify_group_cancellation(dt, book_time)

    keyboard = get_cancel_booking_keyboard()

    bot.send_message(
        message.chat.id,
        f"❌ Запись на {booking.date.strftime('%d.%m')} "
        f"{booking.time.strftime('%H:%M')} отменена.",
        reply_markup=keyboard
    )


@bot.message_handler(commands=['hide_slot'])
def hide_slot_command(message: Message):
    user = get_user_from_message(message)
    if not user or not user.is_staff:
        bot.send_message(message.chat.id, '❌ Нет доступа')
        return

    parts = message.text.split()
    # /hide_slot 2026-11-27 16:10 [причина]
    # /hide_slot day 4 16:10 [причина]
    try:
        if parts[1] == 'day':
            day = int(parts[2])
            t = datetime.strptime(parts[3], '%H:%M').time()
            reason = ' '.join(parts[4:]) if len(parts) > 4 else ''
            obj, created = HiddenSlot.objects.get_or_create(
                day_of_week=day, time=t,
                defaults={'reason': reason},
            )
        else:
            dt = datetime.strptime(parts[1], '%Y-%m-%d').date()
            t = datetime.strptime(parts[2], '%H:%M').time()
            reason = ' '.join(parts[3:]) if len(parts) > 3 else ''
            obj, created = HiddenSlot.objects.get_or_create(
                date=dt, time=t,
                defaults={'reason': reason},
            )
    except (IndexError, ValueError):
        bot.send_message(
            message.chat.id,
            'Формат:\n'
            '`/hide_slot 2026-11-27 16:10 причина` — на дату\n'
            '`/hide_slot day 4 16:10 причина` — каждую пятницу',
            parse_mode='Markdown',
        )
        return

    if created:
        bot.send_message(message.chat.id, f'✅ Скрыт: {obj}')
    else:
        bot.send_message(message.chat.id, f'ℹ️ Уже скрыт: {obj}')


@bot.message_handler(commands=['unhide_slot'])
def unhide_slot_command(message: Message):
    user = get_user_from_message(message)
    if not user or not user.is_staff:
        bot.send_message(message.chat.id, '❌ Нет доступа')
        return

    parts = message.text.split()
    try:
        if parts[1] == 'day':
            day = int(parts[2])
            t = datetime.strptime(parts[3], '%H:%M').time()
            deleted, _ = HiddenSlot.objects.filter(
                day_of_week=day, time=t,
            ).delete()
        else:
            dt = datetime.strptime(parts[1], '%Y-%m-%d').date()
            t = datetime.strptime(parts[2], '%H:%M').time()
            deleted, _ = HiddenSlot.objects.filter(date=dt, time=t).delete()
    except (IndexError, ValueError):
        bot.send_message(message.chat.id, '❌ Неверный формат')
        return

    if deleted:
        bot.send_message(message.chat.id, '✅ Слот снова доступен')
    else:
        bot.send_message(message.chat.id, 'ℹ️ Такой слот не был скрыт')


@bot.message_handler(commands=['hidden_slots'])
def hidden_slots_command(message: Message):
    user = get_user_from_message(message)
    if not user or not user.is_staff:
        bot.send_message(message.chat.id, '❌ Нет доступа')
        return

    items = HiddenSlot.objects.all()[:50]
    if not items:
        bot.send_message(message.chat.id, '📭 Скрытых слотов нет')
        return

    lines = []
    for h in items:
        if h.date:
            lines.append(f'• {h.date} {h.time.strftime("%H:%M")} — {h.reason or "—"}')
        else:
            lines.append(f'• День {h.day_of_week} {h.time.strftime("%H:%M")} — {h.reason or "—"}')
    bot.send_message(message.chat.id, 'Скрытые слоты:\n' + '\n'.join(lines))
