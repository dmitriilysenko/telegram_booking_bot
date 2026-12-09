from django.contrib import admin
from django.utils.html import format_html

from .models import (
    User, Booking, Review, AirsoftTraining, AirsoftConfirmation, HiddenSlot
)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'telegram_id', 'display_name', 'username',
        'last_name', 'first_name', 'patronymic', 'position', 'gender',
        'is_airsoft_member', 'is_staff', 'is_trainer',
    )
    list_filter = ('is_airsoft_member', 'gender', 'is_staff', 'is_trainer')
    search_fields = ('telegram_id', 'username', 'display_name', 'first_name', 'last_name')
    list_editable = ('is_airsoft_member', 'is_staff', 'is_trainer')
    readonly_fields = ('registered_at',)
    list_display_links = ('display_name',)
    ordering = ('-registered_at',)
    fieldsets = (
        ('Основная информация', {
            'fields': (
                'telegram_id', 'username', 'last_name', 'first_name',
                'patronymic', 'display_name', 'position', 'birth_date',
                'gender',
            ),
        }),
        ('Флаги', {
            'fields': ('is_airsoft_member', 'is_staff', 'is_trainer'),
        }),
        ('Дата регистрации', {
            'fields': ('registered_at',),
            'classes': ('collapse',),
        }),
    )


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'date', 'time', 'is_active')
    list_filter = ('is_active', 'date', 'time')
    search_fields = ('user__telegram_id', 'user__display_name', 'user__username')
    readonly_fields = ('created_at',)
    ordering = ('-is_active', '-date', '-time')
    actions = ('mark_as_active', 'mark_as_inactive')

    @admin.action(description='Активировать')
    def mark_as_active(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'Активировано {updated}')

    @admin.action(description='Деактивировать')
    def mark_as_inactive(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'Деактивировано {updated}')


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'user', 'text', 'decision', 'is_active',
        'image_preview', 'created_date',
    )
    list_filter = ('is_active', 'created_at')
    search_fields = ('user__display_name', 'text', 'decision')
    list_editable = ('is_active',)
    readonly_fields = ('created_at', 'image_preview')
    ordering = ('-is_active', '-created_at')
    fieldsets = (
        ('Отзыв', {
            'fields': ('user', 'text', 'image', 'image_preview', 'created_at'),
        }),
        ('Модерация', {
            'fields': ('decision', 'is_active'),
        }),
    )

    @admin.display(description='Дата', ordering='created_at')
    def created_date(self, obj):
        return obj.created_at.strftime('%d.%m.%Y')

    @admin.display(description='Картинка')
    def image_preview(self, obj):
        if obj.image:
            return format_html(
                '<a href="{}" target="_blank">'
                '<img src="{}" style="max-height: 150px; max-width: 200px;" />'
                '</a>',
                obj.image.url,
                obj.image.url,
            )
        return '—'


@admin.register(AirsoftTraining)
class AirsoftTrainingAdmin(admin.ModelAdmin):
    list_display = ('id', 'week_start', 'status', 'cancelled_by', 'updated_at')
    list_filter = ('status', 'week_start')
    readonly_fields = ('updated_at',)
    ordering = ('-week_start',)


@admin.register(AirsoftConfirmation)
class AirsoftConfirmationAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'week_start', 'confirmed', 'created_at')
    list_filter = ('confirmed', 'week_start')
    search_fields = ('user__display_name', 'user__telegram_id')
    readonly_fields = ('created_at',)
    ordering = ('-week_start', 'user')


@admin.register(HiddenSlot)
class HiddenSlotAdmin(admin.ModelAdmin):
    list_display = ('id', 'date', 'day_of_week', 'time', 'reason', 'created_at')
    list_filter = ('day_of_week', 'date')
    search_fields = ('reason',)
    ordering = ('-created_at',)
