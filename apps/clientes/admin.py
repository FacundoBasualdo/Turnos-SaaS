from django.contrib import admin

from .models import Cliente


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ("apellido", "nombre", "telefono", "tenant")
    search_fields = ("apellido", "nombre", "telefono", "tenant__name")
    list_filter = ("tenant",)
