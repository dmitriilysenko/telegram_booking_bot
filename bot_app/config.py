from datetime import date, time

MAX_PEOPLE_PER_SLOT = 2

MONDAY, TUESDAY, WEDNESDAY, THURSDAY, FRIDAY, SATURDAY, SUNDAY = range(7)

SLOTS_BY_DAY = {
    TUESDAY: (time(11, 30), time(11, 45), time(12, 0), time(17, 10)),
    THURSDAY: (time(11, 30), time(11, 45), time(12, 0), time(17, 10)),
    FRIDAY: (time(11, 30), time(11, 45), time(12, 0), time(16, 10)),
}

VALID_SLOTS = [
    (day, time_obj)
    for day, times in SLOTS_BY_DAY.items()
    for time_obj in times
]

WEEKDAY_NAMES = {
    MONDAY: 'Понедельник',
    TUESDAY: 'Вторник',
    WEDNESDAY: 'Среда',
    THURSDAY: 'Четверг',
    FRIDAY: 'Пятница',
    SATURDAY: 'Суббота',
    SUNDAY: 'Воскресенье',
}

WEEKDAY_NAMES_SHORT = {
    MONDAY: 'Пн',
    TUESDAY: 'Вт',
    WEDNESDAY: 'Ср',
    THURSDAY: 'Чт',
    FRIDAY: 'Пт',
    SATURDAY: 'Сб',
    SUNDAY: 'Вс',
}
BOOKING_OPEN_HOUR = 9

PREDETERMINED_SLOTS = [
    (230747082, 3, time(11, 45))
]

NON_WORKING_DATES = {
    # --- 2026 ---
    # Новогодние каникулы: 31.12.2025 — 11.01.2026
    date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3),
    date(2026, 1, 4), date(2026, 1, 5), date(2026, 1, 6),
    date(2026, 1, 7), date(2026, 1, 8), date(2026, 1, 9),
    date(2026, 1, 10), date(2026, 1, 11),
    # День защитника Отечества
    date(2026, 2, 21), date(2026, 2, 22), date(2026, 2, 23),
    # Международный женский день
    date(2026, 3, 7), date(2026, 3, 8), date(2026, 3, 9),
    # Праздник Весны и Труда
    date(2026, 5, 1), date(2026, 5, 2), date(2026, 5, 3),
    # День Победы
    date(2026, 5, 9), date(2026, 5, 10), date(2026, 5, 11),
    # День России
    date(2026, 6, 12), date(2026, 6, 13), date(2026, 6, 14),
    # День народного единства
    date(2026, 11, 4),
    # 31 декабря (перенос с 4 января)
    date(2026, 12, 31),

    # --- 2027 ---
    # Новогодние каникулы: 31.12.2026 — 10.01.2027
    date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3),
    date(2027, 1, 4), date(2027, 1, 5), date(2027, 1, 6),
    date(2027, 1, 7), date(2027, 1, 8), date(2027, 1, 9),
    date(2027, 1, 10),
    # День защитника Отечества (20.02 — рабочая суббота, 21–23 — выходные)
    date(2027, 2, 21), date(2027, 2, 22), date(2027, 2, 23),
    # Международный женский день
    date(2027, 3, 6), date(2027, 3, 7), date(2027, 3, 8),
    # Праздник Весны и Труда
    date(2027, 5, 1), date(2027, 5, 2), date(2027, 5, 3),
    # День Победы
    date(2027, 5, 8), date(2027, 5, 9), date(2027, 5, 10),
    # День России
    date(2027, 6, 12), date(2027, 6, 13), date(2027, 6, 14),
    # День народного единства (4–7 ноября, 4 дня)
    date(2027, 11, 4), date(2027, 11, 5),
    date(2027, 11, 6), date(2027, 11, 7),
    # 31 декабря (перенос с 3 января)
    date(2027, 12, 31),
}


def is_non_working_day(dt: date) -> bool:
    """Проверяет, является ли дата нерабочей (праздник/перенос)."""
    return dt in NON_WORKING_DATES

def is_valid_slot(day: int, time_obj: time) -> bool:
    """Проверяет, существует ли такой интервал в конфигурации."""
    return (day, time_obj) in VALID_SLOTS


def get_available_slots_text() -> str:
    """
    Возвращает форматированный текст со списком всех интервалов
    Используется для подсказок пользователю при ошибках
    """
    lines = []
    for day, times in SLOTS_BY_DAY.items():
        lines.append(f'\n{WEEKDAY_NAMES[day]}:')
        for t in times:
            lines.append(f'  {t.strftime("%H:%M")}')
    return '\n'.join(lines)


def get_slots_summary() -> str:
    return (
        f'Всего интервалов: {len(VALID_SLOTS)}\n'
        f'Дней: {len(SLOTS_BY_DAY)}\n'
        f'Максимум мест на интервал: {MAX_PEOPLE_PER_SLOT}'
    )


def validate_config():
    if not VALID_SLOTS:
        raise ValueError('❌ Конфигурация пуста!')
    for day in SLOTS_BY_DAY:
        if day not in WEEKDAY_NAMES:
            raise ValueError(f'❌ День {day} отсутствует в WEEKDAY_NAMES')
    unique = set(VALID_SLOTS)
    if len(unique) != len(VALID_SLOTS):
        raise ValueError('❌ Дубликаты интервалов')


# Автоматическая проверка при импорте
validate_config()