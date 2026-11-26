from datetime import date, timedelta, datetime

from django.utils import timezone

from bot_app.models import AirsoftTraining, AirsoftConfirmation
from bot_app.config import WEEKDAY_NAMES


STATUS_ICONS = {
    'pending': '⏳',
    'confirmed': '✅',
    'cancelled': '❌',
}

def get_training_dt(week_start: date) -> datetime:
    """aware datetime тренировки: пятница 16:20."""
    dt = week_start + timedelta(days=4)  # пятница
    return timezone.make_aware(
        datetime.combine(dt, datetime.min.time()).replace(hour=16, minute=20)
    )

def format_airsoft_text(user):
    """
    Возвращает (text, has_upcoming).
    has_upcoming=False — если обе тренировки на текущей неделе уже прошли.
    """
    now = timezone.localtime(timezone.now())
    today = now.date()
    week_start = today - timedelta(days=today.weekday())

    slot_dt = get_training_dt(week_start)
    if slot_dt <= now:
        return '📭 На этой неделе тренировок больше нет.', False

    training = AirsoftTraining.objects.filter(week_start=week_start).first()
    if not training:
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
    lines.extend([f'{i}. {c.user.display_name}' for i, c in
                  enumerate(confirmed, 1)] or ['—'])
    lines.append('')
    lines.append('Не смогут участвовать:')
    lines.extend([f'{i}. {c.user.display_name}' for i, c in
                  enumerate(declined, 1)] or ['—'])

    return '\n'.join(lines), True