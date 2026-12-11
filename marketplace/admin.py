from django.contrib import admin
from django.db import transaction
from django.utils import timezone

from .models import (
    LogCategory,
    LogGroup,
    LogItem,
    LogOrder,
    LogSubCategory,
)


class LogSubCategoryInline(admin.StackedInline):
    model = LogSubCategory
    extra = 0


@admin.register(LogCategory)
class LogCategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'order', 'is_active')
    list_editable = ('order', 'is_active')
    inlines = [LogSubCategoryInline]


@admin.register(LogSubCategory)
class LogSubCategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'category', 'order', 'is_active')
    list_filter = ('category',)
    list_editable = ('order', 'is_active')


class LogItemInline(admin.TabularInline):
    """Add new credential lines here to restock a product."""

    model = LogItem
    extra = 3
    fields = ('content', 'is_sold', 'sold_at')

    # Relisting must be done through LogItemAdmin so old order
    # relationships can be handled safely.
    readonly_fields = ('is_sold', 'sold_at')


@admin.register(LogGroup)
class LogGroupAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'subcategory',
        'price',
        'stock',
        'actual_stock',
        'allow_bulk',
        'max_per_order',
        'is_active',
        'created_at',
    )
    list_filter = (
        'subcategory__category',
        'subcategory',
        'is_active',
        'allow_bulk',
    )
    search_fields = ('name', 'description')
    list_editable = ('price', 'allow_bulk', 'max_per_order', 'is_active')
    readonly_fields = ('stock',)
    inlines = [LogItemInline]

    def save_related(self, request, form, formsets, change):
        # Save inline items first, then synchronize cached stock.
        super().save_related(request, form, formsets, change)

        group = form.instance
        group.stock = group.actual_stock
        group.save(update_fields=['stock'])


@admin.register(LogItem)
class LogItemAdmin(admin.ModelAdmin):
    """Manage, edit and safely relist individual credential lines."""

    list_display = (
        'short_content',
        'group',
        'is_sold',
        'sold_at',
    )
    list_filter = (
        'group__subcategory__category',
        'group',
        'is_sold',
    )
    search_fields = ('content', 'group__name')
    readonly_fields = ('sold_at',)

    def short_content(self, obj):
        if len(obj.content) > 60:
            return obj.content[:60] + '…'
        return obj.content

    short_content.short_description = 'Credentials'

    def save_model(self, request, obj, form, change):
        old_item = None

        if change:
            old_item = LogItem.objects.get(pk=obj.pk)

        with transaction.atomic():
            if not obj.is_sold:
                # The item is available or is being relisted.
                #
                # Preserve previous orders and their credential snapshots,
                # but release the OneToOne relationship so the item can be
                # attached to a new order without a database error.
                LogOrder.objects.filter(item_id=obj.pk).update(item=None)
                obj.sold_at = None

            elif obj.is_sold and obj.sold_at is None:
                obj.sold_at = timezone.now()

            super().save_model(request, obj, form, change)

            # Synchronize both the new group and the previous group if
            # the item was moved between products.
            group_ids = {obj.group_id}

            if old_item:
                group_ids.add(old_item.group_id)

            for group in LogGroup.objects.select_for_update().filter(
                pk__in=group_ids
            ):
                group.stock = group.actual_stock
                group.save(update_fields=['stock'])


@admin.register(LogOrder)
class LogOrderAdmin(admin.ModelAdmin):
    list_display = (
        'group_name',
        'user',
        'price',
        'quantity',
        'status',
        'created_at',
    )
    search_fields = (
        'group_name',
        'user__username',
        'order_id',
    )
    readonly_fields = (
        'user',
        'group',
        'item',
        'group_name',
        'price',
        'quantity',
        'credentials',
        'status',
        'created_at',
    )

    def has_add_permission(self, request):
        return False