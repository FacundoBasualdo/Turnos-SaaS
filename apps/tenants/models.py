import re
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


def clean_subdomain(value):
    """Subdominio DNS-safe: minúsculas, números y guiones."""
    slug = slugify(value or "")[:63]
    slug = re.sub(r"[^a-z0-9-]", "", slug).strip("-")
    return slug


def allocate_subdomain(value, exclude_pk=None):
    base = clean_subdomain(value) or "consultorio"
    candidate = base
    index = 2
    while True:
        qs = Tenant.objects.filter(subdomain=candidate)
        if exclude_pk:
            qs = qs.exclude(pk=exclude_pk)
        if not qs.exists():
            return candidate
        candidate = f"{base[:50]}-{index}"
        index += 1


class Tenant(models.Model):
    PLAN_BASIC = "BASIC"
    PLAN_PRO = "PRO"
    PLAN_CUSTOM = "CUSTOM"
    PLAN_CHOICES = [
        (PLAN_BASIC, "Basic"),
        (PLAN_PRO, "Pro"),
        (PLAN_CUSTOM, "Custom"),
    ]

    name = models.CharField("Nombre del local o profesional", max_length=150)
    slug = models.SlugField(max_length=80, unique=True)
    subdomain = models.CharField("Subdominio", max_length=63, unique=True)
    custom_domain = models.CharField(
        "Dominio propio",
        max_length=255,
        unique=True,
        blank=True,
        null=True,
    )
    plan = models.CharField(max_length=20, choices=PLAN_CHOICES, default=PLAN_BASIC)
    is_active = models.BooleanField("Activo", default=True)
    timezone = models.CharField(
        max_length=64,
        default="America/Argentina/Buenos_Aires",
    )
    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="owned_tenant",
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Cliente (tenant)"
        verbose_name_plural = "Clientes (tenants)"
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if self.custom_domain == "":
            self.custom_domain = None
        if self.custom_domain:
            self.custom_domain = self.custom_domain.strip().lower()
        if not self.subdomain:
            self.subdomain = allocate_subdomain(self.name, exclude_pk=self.pk)
        else:
            self.subdomain = clean_subdomain(self.subdomain) or self.subdomain
        if not self.slug:
            self.slug = self.subdomain
        super().save(*args, **kwargs)

    def servicio_disponible(self):
        """Activo y dentro del período (más días de gracia)."""
        if not self.is_active:
            return False
        try:
            subscription = self.subscription
        except TenantSubscription.DoesNotExist:
            return True
        if subscription.status == TenantSubscription.STATUS_SUSPENDED:
            return False
        if subscription.current_period_end:
            limit = subscription.current_period_end + timedelta(
                days=subscription.grace_period_days or 0
            )
            if timezone.now() > limit:
                return False
        return True

    def esta_activo(self):
        return self.servicio_disponible()

    @property
    def nombre_negocio(self):
        return self.name

    @property
    def subdominio(self):
        return self.subdomain

    @property
    def activo(self):
        return self.is_active

    @property
    def usuario(self):
        return self.owner

    @property
    def telefono(self):
        branding = self.branding_safe
        if branding and branding.whatsapp_contact_number:
            return branding.whatsapp_contact_number
        return ""

    @property
    def fecha_vencimiento(self):
        try:
            return self.subscription.current_period_end
        except TenantSubscription.DoesNotExist:
            return None

    @property
    def branding_safe(self):
        try:
            return self.branding
        except TenantBranding.DoesNotExist:
            return None

    @property
    def flags_safe(self):
        try:
            return self.feature_flags
        except TenantFeatureFlag.DoesNotExist:
            return None

    def __str__(self):
        return f"{self.name} ({self.subdomain})"


class TenantBranding(models.Model):
    FONT_INTER = "Inter, ui-sans-serif, system-ui, sans-serif"
    FONT_SYSTEM = "ui-sans-serif, system-ui, sans-serif"
    FONT_GEORGIA = "Georgia, 'Times New Roman', serif"
    FONT_CHOICES = [
        (FONT_INTER, "Inter"),
        (FONT_SYSTEM, "Sistema"),
        (FONT_GEORGIA, "Serif"),
    ]

    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, related_name="branding"
    )
    logo = models.FileField(upload_to="branding/logos/", blank=True, null=True)
    favicon = models.FileField(upload_to="branding/favicons/", blank=True, null=True)
    primary_color = models.CharField(max_length=7, default="#4f46e5")
    secondary_color = models.CharField(max_length=7, default="#4338ca")
    accent_color = models.CharField(max_length=7, default="#0284c7")
    font_family = models.CharField(
        max_length=80, choices=FONT_CHOICES, default=FONT_INTER
    )
    cover_image = models.FileField(upload_to="branding/covers/", blank=True, null=True)
    welcome_message = models.TextField(
        "Mensaje de bienvenida",
        blank=True,
        default="Gestioná tu agenda de forma simple y rápida.",
    )
    instagram_url = models.URLField(blank=True, default="")
    whatsapp_contact_number = models.CharField(max_length=30, blank=True, default="")

    class Meta:
        verbose_name = "Marca y agenda"
        verbose_name_plural = "Marca y agenda"

    def clean(self):
        for field in ("primary_color", "secondary_color", "accent_color"):
            value = (getattr(self, field) or "").strip()
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
                raise ValidationError({field: "Usá un color hexadecimal, por ejemplo #4f46e5."})
            setattr(self, field, value.lower())

    def __str__(self):
        return f"Marca de {self.tenant.name}"


class TenantFeatureFlag(models.Model):
    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, related_name="feature_flags"
    )
    enable_whatsapp_auto = models.BooleanField("WhatsApp automático", default=False)
    enable_email_auto = models.BooleanField("Email automático", default=True)
    enable_online_payments = models.BooleanField("Pagos online", default=False)
    enable_multi_staff = models.BooleanField("Multi-staff", default=False)
    enable_custom_branding = models.BooleanField("Marca personalizada", default=False)
    enable_analytics = models.BooleanField("Analítica", default=False)

    class Meta:
        verbose_name = "Funciones del plan"
        verbose_name_plural = "Funciones del plan"

    def __str__(self):
        return f"Funciones de {self.tenant.name}"


class TenantSubscription(models.Model):
    STATUS_TRIAL = "TRIAL"
    STATUS_ACTIVE = "ACTIVE"
    STATUS_PAST_DUE = "PAST_DUE"
    STATUS_SUSPENDED = "SUSPENDED"
    STATUS_CHOICES = [
        (STATUS_TRIAL, "Prueba"),
        (STATUS_ACTIVE, "Activa"),
        (STATUS_PAST_DUE, "Pago vencido"),
        (STATUS_SUSPENDED, "Suspendida"),
    ]

    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, related_name="subscription"
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_TRIAL
    )
    current_period_start = models.DateTimeField("Inicio del período")
    current_period_end = models.DateTimeField("Fin del período")
    grace_period_days = models.PositiveIntegerField("Días de gracia", default=3)
    monthly_price = models.DecimalField(
        "Precio mensual", max_digits=10, decimal_places=2, default=0
    )

    class Meta:
        verbose_name = "Suscripción"
        verbose_name_plural = "Suscripciones"

    def __str__(self):
        return f"{self.tenant.name} · {self.get_status_display()}"


class Invoice(models.Model):
    STATUS_DRAFT = "DRAFT"
    STATUS_PENDING = "PENDING"
    STATUS_PAID = "PAID"
    STATUS_VOID = "VOID"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Borrador"),
        (STATUS_PENDING, "Pendiente"),
        (STATUS_PAID, "Pagada"),
        (STATUS_VOID, "Anulada"),
    ]

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="invoices"
    )
    period_label = models.CharField("Período", max_length=32)
    base_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    whatsapp_overage_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=0
    )
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    paid_at = models.DateTimeField(blank=True, null=True)
    payment_reference = models.CharField(
        max_length=100, unique=True, blank=True, null=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Factura"
        verbose_name_plural = "Facturas"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.tenant.name} · {self.period_label} · {self.total_amount}"


class MessageLog(models.Model):
    CHANNEL_WHATSAPP = "WHATSAPP"
    CHANNEL_EMAIL = "EMAIL"
    CHANNEL_CHOICES = [
        (CHANNEL_WHATSAPP, "WhatsApp"),
        (CHANNEL_EMAIL, "Email"),
    ]

    STATUS_QUEUED = "QUEUED"
    STATUS_SENT = "SENT"
    STATUS_DELIVERED = "DELIVERED"
    STATUS_FAILED = "FAILED"
    STATUS_CHOICES = [
        (STATUS_QUEUED, "En cola"),
        (STATUS_SENT, "Enviado"),
        (STATUS_DELIVERED, "Entregado"),
        (STATUS_FAILED, "Fallido"),
    ]

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="message_logs"
    )
    appointment = models.ForeignKey(
        "turnos.Turno",
        on_delete=models.SET_NULL,
        related_name="message_logs",
        blank=True,
        null=True,
    )
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES)
    recipient = models.CharField(max_length=255)
    template_name = models.CharField(max_length=64, blank=True, default="")
    provider_message_id = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_QUEUED
    )
    error_detail = models.TextField(blank=True, default="")
    billable = models.BooleanField(default=False)
    unit_cost_usd = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    unit_cost_ars = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    billing_period = models.CharField(max_length=7, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Envío"
        verbose_name_plural = "Envíos"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["tenant", "billing_period"],
                name="msglog_tenant_period_idx",
            ),
            models.Index(
                fields=["tenant", "channel", "billing_period"],
                name="msglog_usage_idx",
            ),
        ]

    def __str__(self):
        return f"{self.channel} {self.recipient} ({self.status})"
