from telebot.apihelper import ApiTelegramException
from datetime import datetime, timedelta

from django.db import IntegrityError
from telebot.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    CallbackQuery,
)
from django.utils import timezone
from django.core.files.base import ContentFile

from bot_app.models import (
    Booking, User, Review, AirsoftConfirmation, AirsoftTraining
)
from bot_app.core import bot, logger, FakeMessage
from bot_app.config import (
    MAX_PEOPLE_PER_SLOT,
    WEEKDAY_NAMES,
    WEEKDAY_NAMES_SHORT,
    is_valid_slot,
)
from bot_app.keyboards import (
    get_navigation_keyboard, get_airsoft_member_keyboard,
    get_registration_keyboard, get_registration_text, get_return_keyboard
)
from bot_app.services.airsoft import format_airsoft_text
from bot_app.services.schedule import get_current_week_start, get_week_range, \
    get_slots_for_week, is_slot_hidden
from bot_app.services.booking import check_booking_limits
from .commands import book_command, get_user_from_message
from bot_app.scheduler import (
    schedule_cancellation_notification,
    cancel_scheduled_cancellation,
)

def parse_booking_callback_data(data: str):
    """Парсит callback_data кнопки записи: 'book_YYYYMMDD_HHMM' -> (date, time)"""
    try:
        _, date_str, time_str = data.split('_')
        dt = datetime.strptime(date_str, '%Y%m%d').date()
        time_obj = datetime.strptime(time_str, '%H%M').time()
        return dt, time_obj
    except (ValueError, IndexError):
        return None

def get_user_from_callback(call: CallbackQuery):
    """Достаёт User из callback (по telegram_id). Если нет — просит /start."""
    telegram_id = call.from_user.id
    user = User.objects.filter(telegram_id=telegram_id).first()
    if user:
        return user

    logger.warning(f'Пользователь не найден: {telegram_id}')
    bot.send_message(call.message.chat.id, '❌ Ты не зарегистрирован(а)! Напиши /start')
    return None

@bot.callback_query_handler(func=lambda call: call.data == 'book')
def book_from_schedule_callback(call: CallbackQuery):
    """Кнопка «Записаться» из расписания -> book_command."""
    bot.answer_callback_query(call.id)
    user = get_user_from_callback(call)
    if not user:
        return
    fake_message = FakeMessage(call.message.chat.id, call.from_user)
    book_command(fake_message)

@bot.callback_query_handler(func=lambda call: call.data == 'cancel_book')
def cancel_book_callback(call: CallbackQuery):
    """Отмена выбора интервала."""
    bot.answer_callback_query(call.id)
    bot.edit_message_text(
        '❌ Запись отменена.',
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=get_navigation_keyboard(),
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith('book_'))
def confirm_booking_callback(call: CallbackQuery):
    """Выбор интервала (book_YYYYMMDD_HHMM) -> проверки -> Booking."""
    bot.answer_callback_query(call.id, '⏳ Обрабатываю запрос...')
    user = get_user_from_callback(call)
    if not user:
        return
    fem_last = 'а' if user.gender == 'F' else ''
    if user.gender not in ('M', 'F'):
        bot.edit_message_text(
            '❌ Запись доступна только участникам секции.\n'
            'Обратитесь к администратору.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )
        return

    parsed = parse_booking_callback_data(call.data)
    if not parsed:
        bot.answer_callback_query(call.id, '❌ Ошибка! Попробуй снова.')
        return
    dt, time_obj = parsed
    day = dt.weekday()

    if not is_valid_slot(day, time_obj):
        bot.edit_message_text(
            f'❌ Интервал {WEEKDAY_NAMES[day]} {time_obj.strftime("%H:%M")} не существует!',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )
        return

    if is_slot_hidden(dt, time_obj):
        bot.edit_message_text(
            f'❌ Слот {WEEKDAY_NAMES[day]} {time_obj.strftime("%H:%M")} '
            f'больше недоступен для записи.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )
        return

    # Проверка: интервал ещё не наступил
    slot_dt = timezone.make_aware(datetime.combine(dt, time_obj))
    now = timezone.localtime(timezone.now())
    if slot_dt <= now:
        bot.edit_message_text(
            f'❌ Интервал {time_obj.strftime("%H:%M")} уже прошёл.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )
        return

    # Уже записан?
    if Booking.objects.filter(
        user=user, date=dt, time=time_obj, is_active=True
    ).exists():
        bot.edit_message_text(
            f'❌ Ты уже записан{fem_last} на {WEEKDAY_NAMES[day]} {time_obj.strftime("%H:%M")}!',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )
        return

    # Есть места?
    booked_count = Booking.objects.filter(
        date=dt, time=time_obj, is_active=True
    ).count()
    if booked_count >= MAX_PEOPLE_PER_SLOT:
        bot.edit_message_text(
            f'😞 На {WEEKDAY_NAMES[day]} {time_obj.strftime("%H:%M")} мест больше нет.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )
        return

    # Лимиты (1/день, 3/неделю, не прошлое)
    is_allowed, limit_message = check_booking_limits(user, dt)
    if not is_allowed:
        bot.edit_message_text(
            limit_message,
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
            parse_mode='Markdown',
        )
        return

    # Создаём запись (уведомление в группу — раз в день, не здесь)
    try:
        Booking.objects.create(user=user, date=dt, time=time_obj, is_active=True)
        logger.info(f'Создана запись: {user} -> {dt} {time_obj}')
        keyboard = InlineKeyboardMarkup(row_width=2)
        keyboard.add(
            InlineKeyboardButton('📋 Мои записи', callback_data='nav_my_bookings'),
            InlineKeyboardButton('📅 Расписание', callback_data='nav_schedule'),
        )
        keyboard.add(InlineKeyboardButton("🏠 Главное меню", callback_data="nav_main"))
        verb = 'записался' if user.gender == 'M' else 'записалась'
        bot.edit_message_text(
            f'✅ Ты {verb}!\n\n'
            f'📅 {WEEKDAY_NAMES[day]} {dt.strftime("%d.%m")}\n'
            f'⏰ {time_obj.strftime("%H:%M")}\n\n'
            f'Мест осталось: {MAX_PEOPLE_PER_SLOT - booked_count - 1}',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=keyboard,
        )
    except IntegrityError:
        bot.edit_message_text(
            '❌ Произошла ошибка. Возможно, ты уже записан.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )

@bot.callback_query_handler(func=lambda call: call.data == 'cancel_booking')
def cancel_booking_callback(call: CallbackQuery):
    """Начинает отмену: если одна запись — сразу, если несколько — выбор."""
    bot.answer_callback_query(call.id)
    user = get_user_from_callback(call)
    if not user:
        return
    week_start = get_current_week_start()
    week_end = week_start + timedelta(days=6)
    bookings = Booking.objects.filter(
        user=user, is_active=True,
        date__gte=week_start, date__lte=week_end,
    ).order_by('date', 'time')

    if not bookings:
        kb = InlineKeyboardMarkup(row_width=2)
        kb.add(
            InlineKeyboardButton('📝 Записаться', callback_data='book'),
            InlineKeyboardButton('📅 Расписание', callback_data='nav_schedule'),
        )
        bot.edit_message_text(
            '📭 У тебя нет активных записей на текущую неделю.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=kb,
        )
        return

    if len(bookings) == 1:
        booking = bookings.first()
        booking.is_active = False
        booking.save()
        logger.info(f'Отменена запись: {booking}')
        _notify_admins_cancellation(booking.user, booking.date, booking.time)
        keyboard = InlineKeyboardMarkup(row_width=2)
        keyboard.add(
            InlineKeyboardButton('📋 Мои записи', callback_data='nav_my_bookings'),
            InlineKeyboardButton('📅 Расписание', callback_data='nav_schedule'),
        )
        keyboard.add(InlineKeyboardButton("🏠 Главное меню", callback_data="nav_main"))
        bot.edit_message_text(
            f'❌ Запись на {booking.date.strftime("%d.%m")} '
            f'{booking.time.strftime("%H:%M")} отменена.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=keyboard,
        )
        return

    keyboard = InlineKeyboardMarkup(row_width=2)
    for booking in bookings:
        date_str = booking.date.strftime('%Y%m%d')
        time_str = booking.time.strftime('%H%M')
        day_name = WEEKDAY_NAMES_SHORT[booking.date.weekday()]
        button_text = (
            f'{day_name} {booking.date.strftime("%d.%m")} '
            f'{booking.time.strftime("%H:%M")}'
        )
        keyboard.add(InlineKeyboardButton(
            button_text, callback_data=f'cancel_{date_str}_{time_str}',
        ))
    keyboard.add(
        InlineKeyboardButton('❌ Отмена', callback_data='cancel_cancel'),
        InlineKeyboardButton('📋 Мои записи', callback_data='nav_my_bookings'),
    )
    bot.edit_message_text(
        'Выбери запись для отмены:',
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=keyboard,
    )


@bot.callback_query_handler(func=lambda call: call.data == 'cancel_cancel')
def cancel_cancel_callback(call: CallbackQuery):
    """Отмена отмены."""
    bot.answer_callback_query(call.id)
    bot.delete_message(call.message.chat.id, call.message.message_id)
    bot.send_message(
        call.message.chat.id,
        '❌ Отмена отменена. Твои записи сохранены.',
        reply_markup=get_navigation_keyboard(),
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith('cancel_'))
def confirm_cancel_callback(call: CallbackQuery):
    """Подтверждение отмены конкретной записи (cancel_YYYYMMDD_HHMM)."""
    bot.answer_callback_query(call.id)
    user = get_user_from_callback(call)
    if not user:
        return
    try:
        _, date_str, time_str = call.data.split('_')
        dt = datetime.strptime(date_str, '%Y%m%d').date()
        time_obj = datetime.strptime(time_str, '%H%M').time()
    except (ValueError, IndexError):
        bot.send_message(call.message.chat.id, '❌ Ошибка! Попробуй снова.')
        return
    week_start = get_current_week_start()
    week_end = week_start + timedelta(days=6)
    if dt < week_start or dt > week_end:
        bot.edit_message_text(
            '❌ Эта запись не на текущей неделе.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )
        return
    booking = Booking.objects.filter(
        user=user, date=dt, time=time_obj, is_active=True,
    ).first()
    if not booking:
        bot.edit_message_text(
            '❌ Запись не найдена или уже отменена.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_navigation_keyboard(),
        )
        return
    booking.is_active = False
    booking.save()
    _notify_admins_cancellation(user, dt, time_obj)
    logger.info(f'Отменена запись: {booking}')
    keyboard = InlineKeyboardMarkup(row_width=2)
    keyboard.add(
        InlineKeyboardButton('📋 Мои записи', callback_data='nav_my_bookings'),
        InlineKeyboardButton('📅 Расписание', callback_data='nav_schedule'),
    )
    keyboard.add(InlineKeyboardButton("🏠 Главное меню", callback_data="nav_main"))
    bot.edit_message_text(
        f'❌ Запись на {dt.strftime("%d.%m")} {time_obj.strftime("%H:%M")} отменена.',
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=keyboard,
    )


# --- ОТЗЫВ ---

@bot.callback_query_handler(func=lambda call: call.data == 'review')
def review_callback(call: CallbackQuery):
    """Кнопка «Отзыв» -> ждём текст (FSM, 1 шаг)."""
    bot.answer_callback_query(call.id)
    bot.clear_step_handler_by_chat_id(call.message.chat.id)
    keyboard = get_return_keyboard()
    msg = bot.send_message(call.message.chat.id, '✍️ Напиши отзыв о работе бота:', reply_markup=keyboard)
    bot.register_next_step_handler(msg, save_review)


def save_review(message):
    user = get_user_from_message(message)
    if not user:
        return

    # 1. Текст: message.text (обычное) или message.caption (фото/видео/документ)
    text = (message.text or message.caption or '').strip()

    # 2. Картинка: photo (сжатое) или document (как файл)
    image_file = None
    if message.photo:
        file_id = message.photo[-1].file_id          # последний — самый большой
    elif message.document and message.document.mime_type.startswith('image/'):
        file_id = message.document.file_id
    else:
        file_id = None

    if file_id:
        try:
            file_info = bot.get_file(file_id)
            downloaded = bot.download_file(file_info.file_path)
            # имя: file_id + расширение из file_path (или .jpg по умолчанию)
            ext = file_info.file_path.rsplit('.', 1)[-1] if '.' in file_info.file_path else 'jpg'
            image_file = ContentFile(downloaded, name=f'{file_id}.{ext}')
        except Exception as e:
            logger.error(f'Не удалось скачать картинку из отзыва: {e}')
            image_file = None   # текст сохраним, картинку — нет

    # 3. Если ни текста, ни картинки — не сохраняем
    if not text and not image_file:
        bot.send_message(message.chat.id, '❌ Отзыв не может быть пустым')
        return

    # 4. Сохраняем
    review = Review.objects.create(
        user=user,
        text=text or '(без текста)',
        image=image_file,
    )
    bot.send_message(message.chat.id, '✅ Спасибо за отзыв!')

    # 5. Уведомление админам
    admin_text = (
        f'📝 *Новый отзыв*\n\n'
        f'👤 {user.display_name} (@{user.username or "—"})\n'
        f'🕐 {review.created_at:%d.%m.%Y %H:%M}\n'
        f'🖼 Картинка: {"✅" if review.image else "❌"}\n\n'
        f'{text}'
    )
    for staff in User.objects.filter(is_staff=True):
        try:
            bot.send_message(staff.telegram_id, admin_text, parse_mode='Markdown')
            if review.image:
                bot.send_photo(staff.telegram_id, review.image)
        except Exception as e:
            logger.error(f'❌ Уведомление админу {staff.telegram_id}: {e}')


# --- ПРОФИЛЬ ---

@bot.callback_query_handler(func=lambda call: call.data == 'profile_edit_name')
def profile_edit_name(call: CallbackQuery):
    """Кнопка «Изменить имя» -> ждём новое имя (FSM, 1 шаг)."""
    bot.answer_callback_query(call.id)
    bot.clear_step_handler_by_chat_id(call.message.chat.id)
    keyboard = get_return_keyboard()
    msg = bot.send_message(call.message.chat.id, 'Введи новое имя для расписания:', reply_markup=keyboard)
    bot.register_next_step_handler(msg, save_display_name)


def save_display_name(message):
    """Сохраняет display_name из следующего сообщения."""
    user = get_user_from_message(message)
    if not user:
        return
    name = message.text.strip()
    if not name:
        bot.send_message(message.chat.id, '❌ Имя не может быть пустым')
        return
    if User.objects.filter(display_name=name).exclude(pk=user.pk).exists():
        bot.send_message(
            message.chat.id,
            f'❌ Имя «{name}» уже занято. Выбери другое.',
        )
        return
    user.display_name = name
    user.save()
    bot.send_message(message.chat.id, f'✅ Имя изменено: {name}')


# --- РЕГИСТРАЦИЯ (уведомление админу) ---

@bot.callback_query_handler(func=lambda call: call.data.startswith('reg_gender_'))
def reg_gender(call: CallbackQuery):
    bot.answer_callback_query(call.id, '✅')
    _, _, user_id, gender = call.data.split('_')
    user = User.objects.filter(id=int(user_id)).first()
    if not user:
        return
    user.gender = gender
    user.save(update_fields=('gender',))
    bot.edit_message_text(
        get_registration_text(user),
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=get_registration_keyboard(user),
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith('reg_airsoft_'))
def reg_airsoft(call: CallbackQuery):
    bot.answer_callback_query(call.id, '✅')
    _, _, user_id, value = call.data.split('_')
    user = User.objects.filter(id=int(user_id)).first()
    if not user:
        return
    user.is_airsoft_member = value == '1'
    user.save(update_fields=('is_airsoft_member',))
    bot.edit_message_text(
        get_registration_text(user),
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=get_registration_keyboard(user),
    )

# ============================================================
# Airsoft: меню
# ============================================================
@bot.callback_query_handler(func=lambda call: call.data == 'airsoft')
def airsoft_callback(call: CallbackQuery):
    """Кнопка «Airsoft» — проверка is_airsoft_member, вывод тренировок."""
    bot.answer_callback_query(call.id)
    user = get_user_from_callback(call)
    if not user:
        return
    if not user.is_airsoft_member:
        bot.edit_message_text(
            '❌ Вы не состоите в команде Airsoft.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=InlineKeyboardMarkup().add(
                InlineKeyboardButton('🏠 Главное меню', callback_data='nav_main'),
            ),
        )
        return

    text, has_upcoming = format_airsoft_text()   # ← без user
    if has_upcoming:
        keyboard = get_airsoft_member_keyboard()
    else:
        keyboard = InlineKeyboardMarkup().add(
            InlineKeyboardButton('🏠 Главное меню', callback_data='nav_main'),
        )
    bot.edit_message_text(
        text,
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=keyboard,
        parse_mode='Markdown',
    )

# ============================================================
# Airsoft: участник или тренер подтверждает/отказывается
# ============================================================
@bot.callback_query_handler(func=lambda call: call.data in ('airsoft_yes', 'airsoft_no'))
def airsoft_confirm(call: CallbackQuery):
    bot.answer_callback_query(call.id)
    user = get_user_from_callback(call)
    if not user:
        return
    confirmed = call.data == 'airsoft_yes'
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())

    # 1. Любой (тренер или участник) отмечает своё участие
    AirsoftConfirmation.objects.update_or_create(
        user=user, week_start=week_start,
        defaults={'confirmed': confirmed},
    )

    # 2. Если тренер — дополнительно меняет статус тренировки
    if user.is_trainer:
        training, _ = AirsoftTraining.objects.get_or_create(week_start=week_start)
        if confirmed:
            training.status = 'confirmed'
            training.cancelled_by = None
            training.cancelled_at = None
            cancel_scheduled_cancellation(week_start)
        else:
            training.status = 'cancelled'
            training.cancelled_by = user
            training.cancelled_at = timezone.now()
            schedule_cancellation_notification(week_start, user.telegram_id)
        training.save(update_fields=(
            'status', 'cancelled_by', 'cancelled_at', 'updated_at',
        ))

    # 3. Обновляем сообщение
    text, has_upcoming = format_airsoft_text()
    if has_upcoming:
        keyboard = get_airsoft_member_keyboard()
    else:
        keyboard = InlineKeyboardMarkup().add(
            InlineKeyboardButton('🏠 Главное меню', callback_data='nav_main'),
        )
    try:
        bot.edit_message_text(
            text,
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=keyboard,
            parse_mode='Markdown',
        )
    except ApiTelegramException as e:
        if 'message is not modified' not in str(e):
            logger.error(f'Ошибка edit_message_text в airsoft_confirm: {e}')


def _notify_admins_cancellation(user, dt, t):
    """Уведомление админам (в личку) об отмене записи."""
    day_name = WEEKDAY_NAMES[dt.weekday()]
    text = (
        f'❌ *Запись отменена*\n\n'
        f'👤 {user.display_name or user.first_name} '
        f'(@{user.username or "—"})\n'
        f'📅 {day_name} {dt.strftime("%d.%m")}\n'
        f'⏰ {t.strftime("%H:%M")}'
    )
    for staff in User.objects.filter(is_staff=True):
        try:
            bot.send_message(staff.telegram_id, text, parse_mode='Markdown')
        except Exception as e:
            logger.error(f'Уведомление админу {staff.telegram_id}: {e}')

# ============================================================
# ПЕРЕНОС ЗАПИСИ
# ============================================================

@bot.callback_query_handler(func=lambda call: call.data == 'reschedule_booking')
def reschedule_booking_callback(call: CallbackQuery):
    """Начинает перенос: выбор записи (если несколько) или сразу слоты."""
    bot.answer_callback_query(call.id)
    user = get_user_from_callback(call)
    if not user:
        return

    week_start = get_current_week_start()
    bookings = Booking.objects.filter(
        user=user, is_active=True,
        date__gte=week_start,
    ).order_by('date', 'time')

    if not bookings:
        bot.edit_message_text(
            '📭 У тебя нет активных записей на текущую неделю.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    if len(bookings) == 1:
        booking = bookings.first()
        slot_dt = timezone.make_aware(datetime.combine(booking.date, booking.time))
        now = timezone.localtime(timezone.now())
        if slot_dt - now < timedelta(minutes=30):
            bot.edit_message_text(
                '❌ Нельзя перенести запись менее чем за 30 минут до начала.',
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=get_return_keyboard(),
            )
            return
        _show_reschedule_slots(call, booking)
        return

    keyboard = InlineKeyboardMarkup(row_width=1)
    for booking in bookings:
        date_str = booking.date.strftime('%Y%m%d')
        time_str = booking.time.strftime('%H%M')
        day_name = WEEKDAY_NAMES_SHORT[booking.date.weekday()]
        button_text = (
            f'{day_name} {booking.date.strftime("%d.%m")} '
            f'{booking.time.strftime("%H:%M")}'
        )
        keyboard.add(InlineKeyboardButton(
            button_text, callback_data=f'reschedule_{date_str}_{time_str}',
        ))
    keyboard.add(InlineKeyboardButton('❌ Отмена', callback_data='cancel_cancel'))
    bot.edit_message_text(
        'Выбери запись для переноса:',
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=keyboard,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith('reschedule_') and not call.data.startswith('reschedule_to_'))
def select_booking_for_reschedule(call: CallbackQuery):
    """Выбор конкретной записи (reschedule_YYYYMMDD_HHMM)."""
    bot.answer_callback_query(call.id)
    user = get_user_from_callback(call)
    if not user:
        return

    try:
        _, date_str, time_str = call.data.split('_')
        dt = datetime.strptime(date_str, '%Y%m%d').date()
        t = datetime.strptime(time_str, '%H%M').time()
    except (ValueError, IndexError):
        bot.send_message(call.message.chat.id, '❌ Ошибка! Попробуй снова.')
        return

    booking = Booking.objects.filter(
        user=user, date=dt, time=t, is_active=True,
    ).first()
    if not booking:
        bot.edit_message_text(
            '❌ Запись не найдена.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    slot_dt = timezone.make_aware(datetime.combine(dt, t))
    now = timezone.localtime(timezone.now())
    if slot_dt - now < timedelta(minutes=30):
        bot.edit_message_text(
            '❌ Нельзя перенести запись менее чем за 30 минут до начала.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    _show_reschedule_slots(call, booking)


def _show_reschedule_slots(call: CallbackQuery, old_booking: Booking):
    """Показывает доступные слоты для переноса (кроме текущего)."""
    week_start = get_current_week_start()
    week_range = get_week_range(week_start)
    slots = get_slots_for_week(week_start, show_past=False)
    available = [
        s for s in slots
        if s['is_available']
        and not (s['date'] == old_booking.date and s['time'] == old_booking.time)
    ]

    if not available:
        bot.edit_message_text(
            f'😞 На неделе {week_range} нет свободных слотов для переноса.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    old_date_str = old_booking.date.strftime('%Y%m%d')
    old_time_str = old_booking.time.strftime('%H%M')
    keyboard = InlineKeyboardMarkup(row_width=1)
    for slot in available:
        date_str = slot['date'].strftime('%Y%m%d')
        time_str = slot['time'].strftime('%H%M')
        callback_data = f'reschedule_to_{old_date_str}_{old_time_str}_{date_str}_{time_str}'
        places_word = 'место' if slot['free_places'] == 1 else 'места'
        button_text = (
            f"{slot['day_name_short']} {slot['time'].strftime('%H:%M')} "
            f"({slot['free_places']} {places_word})"
        )
        keyboard.add(InlineKeyboardButton(button_text, callback_data=callback_data))
    keyboard.add(InlineKeyboardButton('❌ Отмена', callback_data='cancel_cancel'))

    bot.edit_message_text(
        f'Куда перенести запись с {old_booking.date.strftime("%d.%m")} '
        f'{old_booking.time.strftime("%H:%M")}?',
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=keyboard,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith('reschedule_to_'))
def confirm_reschedule_callback(call: CallbackQuery):
    """Переносит запись: проверки → гасим старую → создаём новую."""
    bot.answer_callback_query(call.id)
    user = get_user_from_callback(call)
    if not user:
        return

    try:
        _, _, old_date_str, old_time_str, new_date_str, new_time_str = call.data.split('_')
        old_dt = datetime.strptime(old_date_str, '%Y%m%d').date()
        old_t = datetime.strptime(old_time_str, '%H%M').time()
        new_dt = datetime.strptime(new_date_str, '%Y%m%d').date()
        new_t = datetime.strptime(new_time_str, '%H%M').time()
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, '❌ Ошибка! Попробуй снова.')
        return

    old_booking = Booking.objects.filter(
        user=user, date=old_dt, time=old_t, is_active=True,
    ).first()
    if not old_booking:
        bot.edit_message_text(
            '❌ Запись не найдена или уже отменена.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    old_slot_dt = timezone.make_aware(datetime.combine(old_dt, old_t))
    now = timezone.localtime(timezone.now())
    if old_slot_dt - now < timedelta(minutes=30):
        bot.edit_message_text(
            '❌ Нельзя перенести запись менее чем за 30 минут до начала.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    day = new_dt.weekday()
    if not is_valid_slot(day, new_t):
        bot.edit_message_text(
            f'❌ Слот {WEEKDAY_NAMES[day]} {new_t.strftime("%H:%M")} не существует!',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    if is_slot_hidden(new_dt, new_t):
        bot.edit_message_text(
            f'❌ Слот {WEEKDAY_NAMES[day]} {new_t.strftime("%H:%M")} '
            f'больше недоступен для переноса.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    new_slot_dt = timezone.make_aware(datetime.combine(new_dt, new_t))
    if new_slot_dt <= now:
        bot.edit_message_text(
            '❌ Новый слот уже прошёл.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    booked_count = Booking.objects.filter(
        date=new_dt, time=new_t, is_active=True,
    ).count()
    if booked_count >= MAX_PEOPLE_PER_SLOT:
        bot.edit_message_text(
            '😞 На новом слоте мест больше нет.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
        return

    old_booking.is_active = False
    old_booking.save(update_fields=('is_active',))

    is_allowed, limit_message = check_booking_limits(user, new_dt)
    if not is_allowed:
        old_booking.is_active = True
        old_booking.save(update_fields=('is_active',))
        bot.edit_message_text(
            limit_message,
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
            parse_mode='Markdown',
        )
        return

    try:
        Booking.objects.create(
            user=user, date=new_dt, time=new_t, is_active=True,
        )
        logger.info(
            f'Перенос: {user} {old_dt} {old_t} -> {new_dt} {new_t}'
        )
        bot.edit_message_text(
            f'✅ Запись перенесена!\n\n'
            f'Было: {WEEKDAY_NAMES[old_dt.weekday()]} {old_dt.strftime("%d.%m")} '
            f'{old_t.strftime("%H:%M")}\n'
            f'Стало: {WEEKDAY_NAMES[new_dt.weekday()]} {new_dt.strftime("%d.%m")} '
            f'{new_t.strftime("%H:%M")}',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
    except IntegrityError:
        old_booking.is_active = True
        old_booking.save(update_fields=('is_active',))
        bot.edit_message_text(
            '❌ Ошибка при переносе. Попробуй позже.',
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=get_return_keyboard(),
        )
