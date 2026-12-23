from django.shortcuts import render
from django.utils import timezone

from apps.tenants.billing import tenant_zone
from apps.tenants.models import Tenant

EXEMPT_PREFIXES = ("/admin/", "/static/", "/media/")
PUBLIC_LABELS = {"www", "admin", "app", "localhost"}


def _base_domain():
    from django.conf import settings

    return (getattr(settings, "BASE_DOMAIN", "") or "").strip().lower()


def _extract_subdomain(host):
    """cliente.tudominio.com y cliente.localhost → cliente. El apex no tiene tenant."""
    base = _base_domain()
    if host in {"localhost", "127.0.0.1"}:
        return None
    if base and host in {base, f"www.{base}"}:
        return None
    if host.endswith(".onrender.com") and host.count(".") == 2:
        return None

    if host.endswith(".localhost"):
        label = host[: -len(".localhost")]
        if "." in label or label in PUBLIC_LABELS or not label:
            return None
        return label

    if base and host.endswith("." + base):
        label = host[: -(len(base) + 1)]
        if "." in label or label in PUBLIC_LABELS or not label:
            return None
        return label

    parts = host.split(".")
    if len(parts) >= 3 and parts[0] not in PUBLIC_LABELS:
        return parts[0]
    return None


def _find_tenant(host):
    custom = (
        Tenant.objects.filter(custom_domain__iexact=host)
        .select_related("branding", "feature_flags", "subscription")
        .first()
    )
    if custom:
        return custom
    subdomain = _extract_subdomain(host)
    if not subdomain:
        return None
    return (
        Tenant.objects.filter(subdomain__iexact=subdomain)
        .select_related("branding", "feature_flags", "subscription")
        .first()
    )


class TenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(":")[0].strip().lower()
        if host.startswith("www.") and _extract_subdomain(host[4:]) is None:
            lookup_host = host
        else:
            lookup_host = host

        if request.path.startswith(EXEMPT_PREFIXES):
            request.tenant = None
            return self.get_response(request)

        tenant = _find_tenant(lookup_host)
        if _extract_subdomain(host) and tenant is None and not Tenant.objects.filter(custom_domain__iexact=host).exists():
            request.tenant = None
            return render(request, "tenants/no_encontrado.html", status=404)

        request.tenant = tenant
        if tenant is not None and not tenant.servicio_disponible():
            timezone.activate(tenant_zone(tenant))
            try:
                return render(request, "tenants/suspendido.html", {"tenant": tenant}, status=403)
            finally:
                timezone.deactivate()

        if tenant is not None:
            timezone.activate(tenant_zone(tenant))
        else:
            timezone.deactivate()
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()


class MustChangePasswordMiddleware:
    """Lleva al dueño a Configuración mientras tenga una clave temporal."""

    EXEMPT_PREFIXES = ("/admin/", "/static/", "/media/", "/cuentas/login/", "/cuentas/logout/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and not user.is_superuser
            and not request.path.startswith(self.EXEMPT_PREFIXES)
            and request.path != "/configuracion/"
        ):
            try:
                must_change = user.profile.must_change_password
            except Exception:
                must_change = False
            if must_change:
                from django.shortcuts import redirect

                return redirect("configuracion")
        return self.get_response(request)
