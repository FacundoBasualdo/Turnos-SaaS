from django.contrib.auth.views import redirect_to_login
from django.http import JsonResponse
from django.shortcuts import redirect, render

from .models import Tenant


def _blocked(request, tenant):
    return render(
        request, "tenants/suspendido.html", {"tenant": tenant}, status=403
    )


def get_request_tenant(request):
    """Resuelve el tenant de la request y verifica que el usuario sea su dueño.

    Devuelve (tenant, error) con error en None, 'login', 'superuser',
    'forbidden' o 'missing'.
    """
    user = getattr(request, "user", None)
    tenant = getattr(request, "tenant", None)

    if user is None or not user.is_authenticated:
        return None, "login"

    if user.is_superuser:
        if tenant is not None:
            return tenant, None
        return None, "superuser"

    owned = (
        Tenant.objects.filter(owner=user)
        .select_related("branding", "feature_flags", "subscription")
        .first()
    )
    if tenant is not None and owned is not None and tenant.pk != owned.pk:
        return None, "forbidden"
    resolved = tenant or owned
    if resolved is None:
        return None, "missing"
    return resolved, None


def tenant_login_required(view):
    def _wrapped(request, *args, **kwargs):
        tenant, error = get_request_tenant(request)
        if error == "login":
            return redirect_to_login(request.get_full_path())
        if error == "superuser":
            return redirect("/admin/")
        if error == "forbidden":
            return render(request, "tenants/prohibido.html", status=403)
        if error == "missing":
            return redirect("login")
        if not tenant.servicio_disponible():
            return _blocked(request, tenant)
        request.tenant = tenant
        return view(request, *args, **kwargs)

    _wrapped.__name__ = getattr(view, "__name__", "tenant_view")
    _wrapped.__doc__ = getattr(view, "__doc__", None)
    return _wrapped


def tenant_ajax_required(view):
    def _wrapped(request, *args, **kwargs):
        tenant, error = get_request_tenant(request)
        if error or tenant is None or not tenant.servicio_disponible():
            return JsonResponse(
                {"success": False, "error": "No autorizado"}, status=403
            )
        request.tenant = tenant
        return view(request, *args, **kwargs)

    _wrapped.__name__ = getattr(view, "__name__", "tenant_ajax")
    _wrapped.__doc__ = getattr(view, "__doc__", None)
    return _wrapped
