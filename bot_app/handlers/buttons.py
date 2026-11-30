from telebot.types import InlineKeyboardButton


def edit_name(callback_data='profile_edit_name') -> InlineKeyboardButton:
    return InlineKeyboardButton('✏️ Изменить имя', callback_data=callback_data)


def my_bookings(callback_data='nav_my_bookings') -> InlineKeyboardButton:
    return InlineKeyboardButton('📋 Мои записи', callback_data=callback_data)


def review(callback_data='review') -> InlineKeyboardButton:
    return InlineKeyboardButton('✍️ Оставить отзыв', callback_data=callback_data)


def nav_main(callback_data='nav_main') -> InlineKeyboardButton:
    return InlineKeyboardButton('🏠 Главное меню', callback_data=callback_data)


def book(callback_data='book') -> InlineKeyboardButton:
    return InlineKeyboardButton('📝 Записаться', callback_data=callback_data)


def schedule(callback_data='nav_schedule') -> InlineKeyboardButton:
    return InlineKeyboardButton('📅 Расписание', callback_data=callback_data)


def airsoft(callback_data='airsoft') -> InlineKeyboardButton:
    return InlineKeyboardButton('🎯 Airsoft', callback_data=callback_data)


def profile(callback_data='nav_profile') -> InlineKeyboardButton:
    return InlineKeyboardButton('👤 Кабинет', callback_data=callback_data)


def cancel(callback_data='cancel_book') -> InlineKeyboardButton:
    return InlineKeyboardButton('❌ Отмена', callback_data=callback_data)


def profile_edit_name(callback_data='profile_edit_name') -> InlineKeyboardButton:
    return edit_name(callback_data)   # алиас, если нужно другое имя

def cancel_booking(callback_data='cancel_booking') -> InlineKeyboardButton:
    return InlineKeyboardButton("❌ Отменить запись", callback_data=callback_data)

def reschedule_booking(callback_data='reschedule_booking') -> InlineKeyboardButton:
    return InlineKeyboardButton("🔄 Перенести запись", callback_data=callback_data)