from datetime import date, timedelta, datetime

from django.utils import timezone

from bot_app.models import AirsoftTraining, AirsoftConfirmation
from bot_app.config import WEEKDAY_NAMES
from telebot.formatting import escape_markdown


STATUS_ICONS = {
    'pending': '⏳',
    'confirmed': '✅',
    'cancelled': '❌',
}


def get_training_dt(week_start: date) -> datetime:
    """
    Возвращает список дат тренировок на неделе:
    - всегда пятница
    - + понедельник, если это второй понедельник месяца (8–14 число)
    """
    friday = week_start + timedelta(days=4)
    dates = [friday]
    monday = week_start  # понедельник — начало недели
    if 8 <= monday.day <= 14:
        dates.append(monday)
    return dates


def format_airsoft_text(training=None):
    """
    Возвращает (text, has_upcoming).
    has_upcoming=False — если тренировка на текущей неделе уже прошла.
    """
    now = timezone.localtime(timezone.now())
    today = now.date()
    week_start = today - timedelta(days=today.weekday())

    slot_dt = get_training_dt(week_start)
    if slot_dt <= now:
        return '📭 На этой неделе тренировок больше нет.', False

    # Если тренировка передана явно — используем её, иначе ищем в БД
    if training is None:
        training = AirsoftTraining.objects.filter(
            week_start=week_start).first()

    if training:
        status = f'{STATUS_ICONS.get(training.status, "")} {training.get_status_display()}'
    else:
        status = '⏳ Тренировка не подтверждена'

    confirmed = AirsoftConfirmation.objects.filter(
        week_start=week_start, confirmed=True,
    ).select_related('user')
    declined = AirsoftConfirmation.objects.filter(
        week_start=week_start, confirmed=False,
    ).select_related('user')

    lines = [
        '🎯 *Airsoft-тренировка*\n',
        f'{WEEKDAY_NAMES[slot_dt.weekday()]} {slot_dt.strftime("%d.%m")} — {slot_dt.strftime("%H:%M")}',
        f'_{status}_',
        '',
        'Подтвердили участие:',
    ]
    lines.extend([f'{i}. {escape_markdown(c.user.display_name)}' for i, c in
                  enumerate(confirmed, 1)] or ['—'])
    lines.append('')
    lines.append('Не смогут участвовать:')
    lines.extend([f'{i}. {c.user.display_name}' for i, c in
                  enumerate(declined, 1)] or ['—'])

    return '\n'.join(lines), True