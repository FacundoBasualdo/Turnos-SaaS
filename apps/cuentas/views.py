from django.contrib.auth import authenticate, login
from django.shortcuts import redirect, render

from apps.tenants.models import Tenant


def custom_login_view(request):
    """Acceso del dueño al panel de su consultorio."""
    error = None
    if request.user.is_authenticated:
        if request.user.is_superuser:
            return redirect("/admin/")
        try:
            if request.user.profile.must_change_password:
                return redirect("configuracion")
        except Exception:
            pass
        return redirect("dashboard_profesional")

    if request.method == "POST":
        username = request.POST.get("username")
        password = request.POST.get("password")
        user = authenticate(request, username=username, password=password)
        if user is not None:
            if user.is_superuser:
                login(request, user)
                return redirect("/admin/")
            if not Tenant.objects.filter(owner=user).exists():
                error = "Este usuario no tiene un consultorio asociado."
            else:
                login(request, user)
                try:
                    must_change = user.profile.must_change_password
                except Exception:
                    must_change = False
                if must_change:
                    return redirect("configuracion")
                return redirect("dashboard_profesional")
        else:
            error = "Usuario o contraseña incorrectos."

    return render(request, "cuentas/login.html", {"error": error})
