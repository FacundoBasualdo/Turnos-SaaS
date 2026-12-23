import re

from .models import Tenant, TenantBranding

_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
_ALLOWED_FONTS = {choice[0] for choice in TenantBranding.FONT_CHOICES}


def _color(value, default):
    if value and _HEX.fullmatch(value.strip()):
        return value.strip().lower()
    return default


def _font(value):
    if value in _ALLOWED_FONTS:
        return value
    return TenantBranding.FONT_INTER


def _related(tenant, attr):
    if tenant is None:
        return None
    try:
        return getattr(tenant, attr)
    except Exception:
        return None


def tenant_branding(request):
    tenant = getattr(request, "tenant", None)
    user = getattr(request, "user", None)
    if tenant is None and user is not None and user.is_authenticated and not user.is_superuser:
        tenant = (
            Tenant.objects.filter(owner=user)
            .select_related("branding", "feature_flags", "subscription")
            .first()
        )

    branding = _related(tenant, "branding")
    flags = _related(tenant, "feature_flags")
    must_change_password = False
    if user is not None and getattr(user, "is_authenticated", False):
        try:
            must_change_password = bool(user.profile.must_change_password)
        except Exception:
            must_change_password = False

    css = {
        "primary": _color(getattr(branding, "primary_color", None), "#4f46e5"),
        "secondary": _color(getattr(branding, "secondary_color", None), "#4338ca"),
        "accent": _color(getattr(branding, "accent_color", None), "#0284c7"),
        "font": _font(getattr(branding, "font_family", None)),
    }
    return {
        "current_tenant": tenant,
        "tenant_branding": branding,
        "tenant_flags": flags,
        "brand_css": css,
        "must_change_password": must_change_password,
    }
