from django.contrib import admin

from .models import Farmer, Product, Profile, Receipt, Settlement, Transaction


@admin.register(Farmer)
class FarmerAdmin(admin.ModelAdmin):
    list_display = ['name', 'contact', 'phone']


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ['user', 'role', 'farmer']


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ['display_name', 'cost', 'price', 'tax_rate', 'active']
    list_filter = ['farmer', 'active']


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ['created_at', 'kind', 'product', 'quantity', 'cost', 'staff', 'settlement']
    list_filter = ['kind', 'product__farmer']


admin.site.register(Receipt)
admin.site.register(Settlement)
