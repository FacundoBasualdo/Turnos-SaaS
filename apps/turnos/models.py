from django.core.exceptions import ValidationError
from django.db import models

from apps.clientes.models import Cliente
from apps.tenants.models import Tenant


class Turno(models.Model):
    ESTADOS = [
        ("pendiente", "Pendiente"),
        ("completado", "Completado"),
        ("reprogramado", "Reprogramado"),
        ("ausente", "Ausente"),
        ("cancelado", "Cancelado"),
    ]
    ESTADOS_ACTIVOS = ("pendiente", "reprogramado")

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="turnos"
    )
    cliente = models.ForeignKey(
        Cliente, on_delete=models.CASCADE, related_name="turnos"
    )
    fecha_hora = models.DateTimeField()
    descripcion = models.TextField(blank=True, null=True)
    estado = models.CharField(max_length=20, choices=ESTADOS, default="pendiente")
    creado = models.DateTimeField(auto_now_add=True)
    recordatorio_enviado = models.BooleanField(default=False)
    wa_sent_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["fecha_hora"]

    def clean(self):
        super().clean()
        if not self.fecha_hora or not self.tenant_id:
            return
        if self.cliente_id and self.cliente.tenant_id != self.tenant_id:
            raise ValidationError("El paciente no pertenece a este consultorio.")
        from apps.turnos.scheduling import ensure_aware

        self.fecha_hora = ensure_aware(self.fecha_hora, self.tenant)

    def __str__(self):
        return f"Turno: {self.cliente} - {self.fecha_hora.strftime('%d/%m/%Y %H:%M')}"
