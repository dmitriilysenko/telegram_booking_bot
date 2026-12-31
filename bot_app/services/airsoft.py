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


def get_training_dates(week_start: date) -> list[date]:
    """
    Возвращает список дат тренировок на неделе:
    - всегда пятница;
    - понедельник — только на нечётных ISO-неделях (чередование).

    Чередование по ISO-номеру недели: неделя 1 — понедельник есть,
    неделя 2 — нет, неделя 3 — есть, и т.д.
    """
    friday = week_start + timedelta(days=4)
    dates = [friday]

    iso_week = week_start.isocalendar()[1]
    if iso_week % 2 == 1:          # нечётная неделя — добавляем понедельник
        dates.append(week_start)

    return sorted(dates)


def format_airsoft_text(training=None):
    """
    Возвращает (text, has_upcoming).
    has_upcoming=False — если все тренировки на текущей неделе уже прошли.
    """
    now = timezone.localtime(timezone.now())
    today = now.date()
    week_start = today - timedelta(days=today.weekday())

    dates = get_training_dates(week_start)
    # Оставляем только будущие даты (сравниваем по дате)
    upcoming_dates = [d for d in dates if d >= today]

    if not upcoming_dates:
        return '📭 На этой неделе тренировок больше нет.', False

    if training is None:
        training = AirsoftTraining.objects.filter(
            date__in=upcoming_dates
        ).first()

    if training:
        status = (
            f'{STATUS_ICONS.get(training.status, "")} '
            f'{training.get_status_display()}'
        )
    else:
        status = '⏳ Тренировка не подтверждена'

    confirmed = AirsoftConfirmation.objects.filter(
        week_start=week_start, confirmed=True,
    ).select_related('user')
    declined = AirsoftConfirmation.objects.filter(
        week_start=week_start, confirmed=False,
    ).select_related('user')

    lines = ['🎯 *Airsoft-тренировка*\n']
    for d in upcoming_dates:
        lines.append(
            f'{WEEKDAY_NAMES[d.weekday()]} {d.strftime("%d.%m")}'
        )
    lines.append(f'_{status}_')
    lines.append('')
    lines.append('Подтвердили участие:')
    lines.extend(
        [f'{i}. {escape_markdown(c.user.display_name)}'
         for i, c in enumerate(confirmed, 1)] or ['—']
    )
    lines.append('')
    lines.append('Не смогут участвовать:')
    lines.extend(
        [f'{i}. {c.user.display_name}'
         for i, c in enumerate(declined, 1)] or ['—']
    )

    return '\n'.join(lines), True
