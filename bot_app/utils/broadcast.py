from typing import Optional

from bot_app.models import User
from bot_app.core import logger, bot


def get_admin_users():
    """Возвращает QuerySet админов (is_staff=True)."""
    return User.objects.filter(is_staff=True)


def get_broadcast_recipients(exclude_telegram_ids: Optional[set] = None):
    """
    Получатели рассылки:
    - заполнено имя (first_name не пустое и не NULL)
    - заполнен пол (gender = 'M' или 'F', т.е. не '')
    - исключены админы (по умолчанию — все is_staff=True)
    """
    if exclude_telegram_ids is None:
        exclude_telegram_ids = set(
            get_admin_users().values_list('telegram_id', flat=True)
        )

    qs = (
        User.objects
        .filter(first_name__isnull=False)
        .exclude(first_name='')
        .exclude(gender='')          # пустой пол — исключаем
        .exclude(telegram_id__in=exclude_telegram_ids)
    )
    return qs


def send_test_to_admins(text: str, parse_mode: Optional[str] = None) -> bool:
    """
    Отправляет тестовое сообщение всем админам (is_staff=True).
    Возвращает True, если хотя бы одному админу доставлено.
    """
    admins = get_admin_users()
    if not admins.exists():
        logger.error("❌ Нет админов (is_staff=True) — тестовая отправка невозможна")
        return False

    delivered = 0
    for admin in admins:
        try:
            bot.send_message(admin.telegram_id, text, parse_mode=parse_mode)
            delivered += 1
            logger.info(f"📢 Тест админу {admin.telegram_id} — ок")
        except Exception as e:
            logger.error(f"❌ Тест админу {admin.telegram_id} не удался: {e}")

    return delivered > 0


def broadcast_to_users(
    text: str,
    exclude_telegram_ids: Optional[set] = None,
    parse_mode: Optional[str] = None,
) -> dict:
    """
    Рассылает текст получателям (см. get_broadcast_recipients).
    Без задержки (получателей мало).

    :return: {'total': int, 'sent': int, 'failed': int}
    """
    users = get_broadcast_recipients(exclude_telegram_ids=exclude_telegram_ids)
    total = users.count()
    sent = 0
    failed = 0

    logger.info(f"📢 Начинаю рассылку: {total} пользователей")

    for user in users.iterator():
        try:
            bot.send_message(user.telegram_id, text, parse_mode=parse_mode)
            sent += 1
        except Exception as e:
            failed += 1
            logger.warning(
                f"⚠️ Не удалось отправить {user.telegram_id} "
                f"({user.first_name}): {e}"
            )

    logger.info(
        f"📢 Рассылка завершена: отправлено {sent}, ошибок {failed} из {total}"
    )
    return {"total": total, "sent": sent, "failed": failed}
