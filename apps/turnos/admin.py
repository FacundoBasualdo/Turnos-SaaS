from django.contrib import admin

from .models import Turno


@admin.register(Turno)
class TurnoAdmin(admin.ModelAdmin):
    list_display = ("fecha_hora", "cliente", "tenant", "estado")
    list_filter = ("estado", "tenant")
    search_fields = ("cliente__apellido", "cliente__nombre", "tenant__name")
