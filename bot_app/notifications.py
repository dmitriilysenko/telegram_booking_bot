from bot_app.core import GROUP_CHAT_ID, bot, logger
from bot_app.services.schedule import format_schedule_text
from .config import WEEKDAY_NAMES
from .models import User
from telebot.formatting import escape_markdown


def _notify_admins_cancellation(user, dt, t):
    """Уведомление админам (в личку) об отмене записи."""
    day_name = WEEKDAY_NAMES[dt.weekday()]
    text = (
        f'❌ *Запись отменена*\n\n'
        f'👤 {escape_markdown(user.display_name or user.first_name)} '
        f'(@{escape_markdown(user.username or "—")})\n'
        f'📅 {day_name} {dt.strftime("%d.%m")}\n'
        f'⏰ {t.strftime("%H:%M")}'
    )
    for staff in User.objects.filter(is_staff=True):
        try:
            bot.send_message(staff.telegram_id, text, parse_mode='Markdown')
        except Exception as e:
            logger.error(f'Уведомление админу {staff.telegram_id}: {e}')

def _notify_group_cancellation(dt, t):
    """Уведомление в группу: запись отменена + актуальное расписание."""
    if not GROUP_CHAT_ID:
        return
    day_name = WEEKDAY_NAMES[dt.weekday()]
    text = (
        f'❌ *Отменена запись на интервал*\n\n'
        f'📅 {day_name} {dt.strftime("%d.%m")}\n'
        f'⏰ {t.strftime("%H:%M")}'
    )
    try:
        bot.send_message(GROUP_CHAT_ID, text, parse_mode='Markdown')
    except Exception as e:
        logger.error(f'Уведомление об отмене в группу: {e}')
        return
    # Обновлённое расписание
    try:
        schedule_text = format_schedule_text(show_past=False)
        bot.send_message(GROUP_CHAT_ID, schedule_text, parse_mode='Markdown')
    except Exception as e:
        logger.error(f'Расписание после отмены: {e}')