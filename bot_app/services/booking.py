from datetime import date, time, datetime, timedelta
from django.utils import timezone

from bot_app.models import Booking, User
from bot_app.config import (
    WEEKDAY_NAMES, BOOKING_OPEN_HOUR,
    PREDETERMINED_SLOTS, MAX_PEOPLE_PER_SLOT,
    is_non_working_day,
)
from .schedule import get_current_week_start
from .schedule import format_schedule_text
from bot_app.core import logger, GROUP_CHAT_ID, bot


def check_booking_limits(user, dt: date, time_obj: time = None) -> tuple:
    """
    Проверяет ограничения для пользователя:
    - Нельзя записаться на прошлое
    - Нельзя записаться в нерабочий день (праздник/перенос)
    - Нельзя записаться ранее BOOKING_OPEN_HOUR понедельника
    - Не более 1 записи в день
    - Не более 3 записей в неделю

    Возвращает (is_allowed, message)
    """
    # Проверка: нельзя записаться на прошлое
    today = timezone.localdate()
    if dt < today:
        return False, "❌ Нельзя записаться на прошедшую дату! Выбери будущую дату."
    if time_obj is not None and dt == today:
        now_time = timezone.localtime(timezone.now()).time()
        if time_obj <= now_time:
            return False, "❌ Нельзя записаться на прошедшее время!"

    if is_non_working_day(dt):
        return False, (
            f"❌ *{dt.strftime('%d.%m.%Y')}* — нерабочий день, занятия не проводятся!\n"
            f"Выбери другую дату."
        )

    # Проверка: нельзя записаться ранее BOOKING_OPEN_HOUR понедельника
    week_start = get_current_week_start()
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
        return False, (
            f"❌ Запись на неделю открывается в *понедельник в {BOOKING_OPEN_HOUR}:00*!\n"
            f"⏳ Осталось: {hours} ч {minutes} мин\n\n"
            f"📅 Следующая неделя откроется: {week_start.strftime('%d.%m')} в {BOOKING_OPEN_HOUR}:00"
        )
    if user.is_staff:
        return True, "✅ Ограничения пройдены (админ)"

    # Проверка: не более 1 записи в день
    today_bookings = Booking.objects.filter(
        user=user,
        date=dt,
        is_active=True
    ).count()

    if today_bookings >= 1:
        return False, "❌ У тебя уже есть запись на этот день! Максимум 1 запись в день."

    # Проверка: не более 3 записей в неделю
    week_end = week_start + timedelta(days=6)

    today = timezone.localdate()
    week_bookings = Booking.objects.filter(
        user=user,
        date__gte=max(week_start, today),
        date__lte=week_end,
        is_active=True
    ).count()

    if week_bookings >= 3:
        return False, f"❌ У тебя уже есть {week_bookings} записей на этой неделе! Максимум 3 записи в неделю."

    return True, "✅ Ограничения пройдены"


def send_group_notification(user, dt: date, time_obj):
    """
    Отправляет уведомление в группу о новой записи:
    1) Сообщение: участник записался
    2) Актуальное расписание
    """
    if not GROUP_CHAT_ID:
        logger.warning("⚠️ GROUP_CHAT_ID не задан! Уведомления не отправляются.")
        return

    day_name = WEEKDAY_NAMES[dt.weekday()]
    username = f"@{user.username}" if user.username else user.first_name

    # Сообщение 1: участник записался
    msg1 = (
        f"📝 *Новая запись!*\n\n"
        f"👤 {username} записался на занятие:\n"
        f"📅 {day_name} {dt.strftime('%d.%m')}\n"
        f"⏰ {time_obj.strftime('%H:%M')}"
    )

    try:
        bot.send_message(GROUP_CHAT_ID, msg1, parse_mode="Markdown")
        logger.info(f"✅ Уведомление в группу отправлено: {user} -> {dt} {time_obj}")
    except Exception as e:
        logger.error(f"❌ Ошибка отправки уведомления: {e}")

    # Сообщение 2: актуальное расписание
    schedule_text = format_schedule_text()
    try:
        bot.send_message(GROUP_CHAT_ID, schedule_text, parse_mode="Markdown")
    except Exception as e:
        logger.error(f"❌ Ошибка отправки расписания: {e}")


def reserve_predetermined_slots() -> int:
    """
    Создаёт предварительные записи на текущую неделю.
    Вызывается при открытии записи (пн в BOOKING_OPEN_HOUR).
    Возвращает количество созданных записей.
    """
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    created = 0
    skipped = 0

    for telegram_id, day, t in PREDETERMINED_SLOTS:
        # 1. Вычисляем дату слота на текущей неделе
        days_ahead = day - week_start.weekday()
        if days_ahead < 0:
            days_ahead += 7
        dt = week_start + timedelta(days=days_ahead)

        if is_non_working_day(dt):
            logger.info(
                f'ℹ️ PREDETERMINED: {dt} — нерабочий день, слот пропущен'
            )
            skipped += 1
            continue

        # 2. Находим пользователя
        user = User.objects.filter(telegram_id=telegram_id).first()
        if not user:
            logger.warning(
                f'⚠️ PREDETERMINED: пользователь {telegram_id} не найден'
            )
            skipped += 1
            continue

        # 3. Идемпотентность: если запись уже есть — не дублируем
        exists = Booking.objects.filter(
            user=user, date=dt, time=t, is_active=True,
        ).exists()
        if exists:
            logger.info(
                f'ℹ️ PREDETERMINED: у {user} уже есть запись на {dt} {t}'
            )
            skipped += 1
            continue

        # 4. Проверка: есть места (не переполнить слот)
        booked_count = Booking.objects.filter(
            date=dt, time=t, is_active=True,
        ).count()
        if booked_count >= MAX_PEOPLE_PER_SLOT:
            logger.warning(
                f'⚠️ PREDETERMINED: слот {dt} {t} заполнен, {user} не записан'
            )
            skipped += 1
            continue

        # 5. Создаём запись
        try:
            Booking.objects.create(
                user=user, date=dt, time=t, is_active=True,
            )
            created += 1
            logger.info(f'✅ PREDETERMINED: {user} -> {dt} {t}')
        except Exception as e:
            logger.error(f'❌ PREDETERMINED: ошибка для {user} {dt} {t}: {e}')
            skipped += 1

    logger.info(
        f'📋 PREDETERMINED: создано {created}, пропущено {skipped}'
    )
    return created
