from datetime import timedelta

from django import forms
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import (
    CommonPasswordValidator,
    MinimumLengthValidator,
    validate_password,
)
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.cuentas.models import UserProfile
from apps.tenants.billing import current_billing_period, get_monthly_whatsapp_usage
from apps.tenants.models import (
    Invoice,
    MessageLog,
    Tenant,
    TenantBranding,
    TenantFeatureFlag,
    TenantSubscription,
    allocate_subdomain,
    clean_subdomain,
)

User = get_user_model()


class TenantAdminForm(forms.ModelForm):
    owner_username = forms.CharField(
        required=False,
        label="Usuario inicial",
        help_text="Ejemplo: nombre.apellido o nombrelocal.",
    )
    owner_password = forms.CharField(
        required=False,
        label="Contraseña inicial",
        widget=forms.PasswordInput(render_value=True),
        help_text="Clave temporal (puede ser el DNI). Se obliga a cambiarla al ingresar.",
    )
    owner_email = forms.EmailField(required=False, label="Email del dueño (opcional)")
    owner_first_name = forms.CharField(required=False, label="Nombre del dueño")
    owner_last_name = forms.CharField(required=False, label="Apellido del dueño")
    trial_days = forms.IntegerField(
        required=False,
        initial=14,
        min_value=1,
        label="Días de prueba",
        help_text="Se usa si no cargás la suscripción en el recuadro de abajo.",
    )

    class Meta:
        model = Tenant
        fields = [
            "name",
            "slug",
            "subdomain",
            "custom_domain",
            "plan",
            "is_active",
            "timezone",
            "owner",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["subdomain"].required = False
        self.fields["slug"].required = False
        self.fields["owner"].required = False
        if self.instance.pk:
            for name in (
                "owner_username",
                "owner_password",
                "owner_email",
                "owner_first_name",
                "owner_last_name",
                "trial_days",
            ):
                self.fields.pop(name, None)

    def clean(self):
        cleaned = super().clean()
        name = (cleaned.get("name") or "").strip()
        subdomain = clean_subdomain(cleaned.get("subdomain") or "")
        if not subdomain and name:
            subdomain = allocate_subdomain(name, exclude_pk=self.instance.pk)
        cleaned["subdomain"] = subdomain
        if subdomain:
            self.instance.subdomain = subdomain
        slug = clean_subdomain(cleaned.get("slug") or "") or subdomain
        cleaned["slug"] = slug

        if not self.instance.pk:
            username = (cleaned.get("owner_username") or "").strip()
            password = cleaned.get("owner_password") or ""
            if not username:
                self.add_error("owner_username", "Indicá el usuario inicial del dueño.")
            elif User.objects.filter(username__iexact=username).exists():
                self.add_error("owner_username", "Ese usuario ya existe.")
            else:
                cleaned["owner_username"] = username
            if not password:
                self.add_error("owner_password", "Indicá la contraseña inicial.")
            else:
                try:
                    validate_password(
                        password,
                        password_validators=[
                            MinimumLengthValidator(min_length=6),
                            CommonPasswordValidator(),
                        ],
                    )
                except ValidationError as exc:
                    self.add_error("owner_password", exc)
        return cleaned


class TenantBrandingInline(admin.StackedInline):
    model = TenantBranding
    extra = 1
    max_num = 1
    can_delete = False
    formfield_overrides = {
        models.CharField: {
            "widget": forms.TextInput(
                attrs={
                    "type": "color",
                    "style": "width: 70px; height: 36px; padding: 2px; cursor: pointer;",
                }
            )
        }
    }


class TenantFeatureFlagInline(admin.StackedInline):
    model = TenantFeatureFlag
    extra = 1
    max_num = 1
    can_delete = False


class TenantSubscriptionInline(admin.StackedInline):
    model = TenantSubscription
    extra = 1
    max_num = 1
    can_delete = False


class InvoiceInline(admin.TabularInline):
    model = Invoice
    extra = 0
    fields = (
        "period_label",
        "base_amount",
        "whatsapp_overage_amount",
        "total_amount",
        "status",
        "paid_at",
        "payment_reference",
    )


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    form = TenantAdminForm
    inlines = [
        TenantBrandingInline,
        TenantFeatureFlagInline,
        TenantSubscriptionInline,
        InvoiceInline,
    ]
    list_display = ("name", "subdomain", "plan", "is_active", "owner", "whatsapp_mes_actual")
    list_filter = ("plan", "is_active")
    search_fields = ("name", "subdomain", "custom_domain", "owner__username")
    readonly_fields = ("created_at", "whatsapp_mes_actual")

    def get_fieldsets(self, request, obj=None):
        base_fields = (
            "name",
            "slug",
            "subdomain",
            "custom_domain",
            "plan",
            "is_active",
            "timezone",
            "owner",
            "created_at",
            "whatsapp_mes_actual",
        )
        if obj is not None:
            return [(None, {"fields": base_fields})]
        return [
            (None, {"fields": base_fields}),
            (
                "Acceso inicial del dueño",
                {
                    "fields": (
                        "owner_username",
                        "owner_password",
                        "owner_email",
                        "owner_first_name",
                        "owner_last_name",
                        "trial_days",
                    )
                },
            ),
        ]

    @admin.display(description="WhatsApp del mes")
    def whatsapp_mes_actual(self, obj):
        if not obj.pk:
            return "—"
        period = current_billing_period(obj)
        usage = get_monthly_whatsapp_usage(obj, period)
        return (
            f"{usage['messages']} msg · USD {usage['total_usd']} · "
            f"ARS {usage['total_ars']} ({period})"
        )

    def save_model(self, request, obj, form, change):
        if not change:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=form.cleaned_data["owner_username"],
                    password=form.cleaned_data["owner_password"],
                    email=form.cleaned_data.get("owner_email") or "",
                    first_name=form.cleaned_data.get("owner_first_name") or "",
                    last_name=form.cleaned_data.get("owner_last_name") or "",
                )
                profile, _created = UserProfile.objects.get_or_create(user=user)
                profile.must_change_password = True
                profile.save(update_fields=["must_change_password"])
                obj.owner = user
                super().save_model(request, obj, form, change)
        else:
            super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        tenant = form.instance
        TenantBranding.objects.get_or_create(tenant=tenant)
        TenantFeatureFlag.objects.get_or_create(
            tenant=tenant,
            defaults={"enable_whatsapp_auto": tenant.plan == Tenant.PLAN_PRO},
        )
        if not TenantSubscription.objects.filter(tenant=tenant).exists():
            days = 14
            if not change:
                days = form.cleaned_data.get("trial_days") or 14
            now = timezone.now()
            TenantSubscription.objects.create(
                tenant=tenant,
                status=TenantSubscription.STATUS_TRIAL,
                current_period_start=now,
                current_period_end=now + timedelta(days=days),
                grace_period_days=3,
                monthly_price=0,
            )


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("tenant", "period_label", "total_amount", "status", "paid_at")
    list_filter = ("status",)
    search_fields = ("tenant__name", "period_label", "payment_reference")


@admin.register(MessageLog)
class MessageLogAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "tenant",
        "channel",
        "recipient",
        "template_name",
        "status",
        "billable",
        "billing_period",
    )
    list_filter = ("channel", "status", "billable", "billing_period")
    search_fields = ("recipient", "provider_message_id", "tenant__name")
    readonly_fields = [field.name for field in MessageLog._meta.fields]
