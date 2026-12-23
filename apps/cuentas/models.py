from django.conf import settings
from django.db import models


class UserProfile(models.Model):
    """Datos de acceso del dueño o staff. La clave temporal del alta obliga a rotarla."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    must_change_password = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Perfil de acceso"
        verbose_name_plural = "Perfiles de acceso"

    def __str__(self):
        return f"Perfil de {self.user.get_username()}"
