from django.db import models
from django.db.models import Q


class User(models.Model):
    """Модель пользователя Telegram"""
    telegram_id = models.BigIntegerField(unique=True, verbose_name="Telegram ID")
    username = models.CharField(max_length=150, blank=True, null=True, verbose_name="Username")
    last_name = models.CharField(max_length=150, blank=True, null=True, verbose_name="Фамилия")
    first_name = models.CharField(max_length=150, verbose_name="Имя")
    patronymic = models.CharField(max_length=150, blank=True, null=True, verbose_name="Отчество")
    display_name = models.CharField(
        max_length=150, blank=True, default='', verbose_name='Никнейм'
    )
    gender = models.CharField(
        max_length=1,
        choices=(('M', 'Парень'), ('F', 'Девушка')),
        blank=True, default='', verbose_name='Пол',
    )
    is_airsoft_member = models.BooleanField(
        default=False, verbose_name='Airsoft'
    )
    position = models.CharField(
        max_length=150, blank=True, default='', verbose_name='Должность',
    )
    birth_date = models.DateField(
        null=True, blank=True, verbose_name='Дата рождения',
    )
    is_staff = models.BooleanField(default=False, verbose_name='Админ')
    is_trainer = models.BooleanField(default=False, verbose_name='Тренер')
    registered_at = models.DateTimeField(auto_now_add=True, verbose_name='Дата регистрации')

    def __str__(self):
        return self.display_name or f'{self.first_name} {self.last_name or ""}'.strip()

    class Meta:
        verbose_name = "Участник"
        verbose_name_plural = "Участники"
        constraints = (
            models.UniqueConstraint(
                fields=['display_name'],
                condition=~models.Q(display_name=''),
                name='unique_nonempty_display_name',
            ),
        )


class Booking(models.Model):
    """Модель записи на занятие"""
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='bookings',
        verbose_name="Пользователь"
    )
    date = models.DateField(verbose_name="Дата занятия")
    time = models.TimeField(verbose_name="Время занятия")
    is_active = models.BooleanField(default=True, verbose_name="Активна")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    def __str__(self):
        return f"{self.user} — {self.date} {self.time.strftime('%H:%M')}"

    class Meta:
        verbose_name = "Запись"
        verbose_name_plural = "Записи"
        # Защита от дублей: пользователь не может записаться дважды на одно время
        constraints = (
            models.UniqueConstraint(
                fields=['user', 'date', 'time'],
                condition=models.Q(is_active=True),
                name='unique_active_booking'
            ),
        )
        ordering = ('date', 'time')


class Review(models.Model):
    """Отзыв о работе бота"""
    user = models.ForeignKey(
        User, on_delete=models.CASCADE,
        related_name='reviews', verbose_name='Пользователь',
    )
    text = models.TextField(verbose_name='Отзыв')
    image = models.ImageField(
        upload_to='reviews/%Y/%m/',
        null=True, blank=True,
        verbose_name='Картинка',
    )
    decision = models.TextField(verbose_name='Решение', blank=True, default='',)
    is_active = models.BooleanField(default=True, verbose_name="Активен")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Дата')

    def __str__(self):
        return f'{self.user}: {self.text[:50]}'

    class Meta:
        verbose_name = 'Отзыв'
        verbose_name_plural = 'Отзывы'
        ordering = ('-created_at',)


class AirsoftTraining(models.Model):
    """
    Airsoft-тренировка (конкретная дата).

    Статус меняет тренер (is_trainer) через бот:
    - pending   — тренер ещё не подтвердил
    - confirmed — тренировка подтверждена
    - cancelled — тренировка отменена
    """
    STATUS_CHOICES = (
        ('pending', 'Тренировка не подтверждена'),
        ('confirmed', 'Тренировка подтверждена'),
        ('cancelled', 'Тренировка отменена'),
    )
    date = models.DateField(verbose_name='Дата тренировки')
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default='pending',
        verbose_name='Статус',
    )
    updated_at = models.DateTimeField(auto_now=True)
    cancelled_by = models.ForeignKey(
        'User', null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='airsoft_cancellations',
        verbose_name='Кто отменил',
    )
    cancelled_at = models.DateTimeField(
        null=True, blank=True, verbose_name='Когда отменил',
    )

    class Meta:
        verbose_name = 'Airsoft-тренировка'
        verbose_name_plural = 'Airsoft-тренировки'
        constraints = (
            models.UniqueConstraint(fields=('date',), name='unique_airsoft_training'),
        )
        ordering = ('date',)

    def __str__(self):
        return f'{self.date} — {self.get_status_display()}'


class AirsoftConfirmation(models.Model):
    user = models.ForeignKey(
        User, on_delete=models.CASCADE,
        related_name='airsoft_confirmations', verbose_name='Пользователь',
    )
    week_start = models.DateField(verbose_name='Неделя')
    confirmed = models.BooleanField(default=False, verbose_name='Подтверждено')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Подтверждение airsoft'
        verbose_name_plural = 'Подтверждения airsoft'
        constraints = (
            models.UniqueConstraint(
                fields=('user', 'week_start'),
                name='unique_airsoft_confirmation',
            ),
        )

    def __str__(self):
        status = '✅' if self.confirmed else '❌'
        return f'{self.user} — {self.week_start} — {status}'


class HiddenSlot(models.Model):
    """Скрытый слот. Может быть на конкретную дату или на день недели."""
    date = models.DateField(
        null=True, blank=True, verbose_name='Дата',
        help_text='Если задано — скрыт только этот день.',
    )
    day_of_week = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='День недели',
        help_text='0=Пн, 1=Вт, ..., 6=Вс. Если задано — скрыт каждый этот день.',
    )
    time = models.TimeField(verbose_name='Время')
    reason = models.CharField(max_length=255, blank=True, default='', verbose_name='Причина')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Скрытый слот'
        verbose_name_plural = 'Скрытые слоты'
        constraints = (
            models.UniqueConstraint(
                fields=('date', 'day_of_week', 'time'),
                name='unique_hidden_slot',
            ),
            models.CheckConstraint(
                condition=Q(date__isnull=False, day_of_week__isnull=True) |
                          Q(date__isnull=True, day_of_week__isnull=False),
                name='hidden_slot_either_date_or_day',
            ),
        )

    def __str__(self):
        if self.date:
            return f'{self.date} {self.time.strftime("%H:%M")} — {self.reason or "—"}'
        return f'День {self.day_of_week} {self.time.strftime("%H:%M")} — {self.reason or "—"}'
