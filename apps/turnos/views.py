import threading
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError
from django.db import connection, models
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.clientes.models import Cliente
from apps.cuentas.forms import AccountForm
from apps.cuentas.models import UserProfile
from apps.tenants.access import tenant_ajax_required, tenant_login_required
from apps.tenants.billing import current_billing_period, get_monthly_whatsapp_usage
from apps.tenants.forms import TenantBrandingForm
from apps.tenants.models import TenantBranding
from apps.turnos.models import Turno
from apps.turnos.scheduling import ensure_aware
from apps.turnos.utils import enviar_correo_turno, enviar_whatsapp_turno


def _validation_message(exc):
    if getattr(exc, "messages", None):
        return exc.messages[0]
    return "No se pudo guardar el turno."


def _enviar_notificaciones_background(turno, tipo="creacion"):
    """Ejecuta los envíos en segundo plano sin frenar la respuesta web."""
    try:
        enviar_correo_turno(turno, tipo=tipo)
        enviar_whatsapp_turno(turno, tipo=tipo)
    finally:
        connection.close()


def _notificar(turno, tipo):
    threading.Thread(
        target=_enviar_notificaciones_background,
        args=(turno, tipo),
        daemon=True,
    ).start()


@tenant_login_required
def dashboard_profesional(request):
    """Panel principal del profesional."""
    tenant = request.tenant
    clientes = Cliente.objects.filter(tenant=tenant)
    ahora = timezone.now()
    hoy = timezone.localdate()
    turnos = (
        Turno.objects.filter(tenant=tenant)
        .filter(models.Q(fecha_hora__date=hoy) | models.Q(fecha_hora__gte=ahora))
        .select_related("cliente")
        .order_by("fecha_hora")
    )
    dias_restantes = None
    vencimiento = tenant.fecha_vencimiento
    if vencimiento:
        dias_restantes = (vencimiento - ahora).days

    renewal_url = getattr(settings, "RENEWAL_URL", "") or ""
    if not renewal_url:
        renewal_phone = "".join(
            ch for ch in (getattr(settings, "RENEWAL_WHATSAPP_NUMBER", "") or "") if ch.isdigit()
        )
        if renewal_phone:
            msg = quote(f"Hola, quiero renovar la suscripción de {tenant.name}.")
            renewal_url = f"https://wa.me/{renewal_phone}?text={msg}"
        else:
            renewal_url = "#"

    analytics = None
    flags = tenant.flags_safe
    if flags and flags.enable_analytics:
        inicio_mes = ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        analytics = {
            "turnos_mes": Turno.objects.filter(
                tenant=tenant, fecha_hora__gte=inicio_mes
            ).count(),
            "clientes": clientes.count(),
            "pendientes": Turno.objects.filter(
                tenant=tenant, estado__in=Turno.ESTADOS_ACTIVOS, fecha_hora__gte=ahora
            ).count(),
        }

    return render(
        request,
        "turnos/dashboard.html",
        {
            "tenant": tenant,
            "clientes": clientes,
            "turnos": turnos,
            "dias_restantes": dias_restantes,
            "renewal_url": renewal_url,
            "analytics": analytics,
        },
    )


@tenant_login_required
def crear_cliente(request):
    tenant = request.tenant
    if request.method == "POST":
        Cliente.objects.create(
            tenant=tenant,
            nombre=(request.POST.get("nombre") or "").strip(),
            apellido=(request.POST.get("apellido") or "").strip(),
            telefono=(request.POST.get("telefono") or "").strip(),
            correo=(request.POST.get("correo") or "").strip() or None,
        )
        return redirect("dashboard_profesional")
    return render(request, "turnos/crear_cliente.html", {"tenant": tenant})


@tenant_login_required
def crear_turno(request):
    tenant = request.tenant
    clientes = Cliente.objects.filter(tenant=tenant)
    error = None
    if request.method == "POST":
        cliente = get_object_or_404(
            Cliente, id=request.POST.get("cliente_id"), tenant=tenant
        )
        try:
            fecha_hora = ensure_aware(request.POST.get("fecha_hora"), tenant)
            Turno.objects.create(
                tenant=tenant,
                cliente=cliente,
                fecha_hora=fecha_hora,
                descripcion=request.POST.get("descripcion") or "",
            )
            return redirect("dashboard_profesional")
        except ValidationError as exc:
            error = _validation_message(exc)
    return render(
        request,
        "turnos/crear_turno.html",
        {"tenant": tenant, "clientes": clientes, "error": error},
    )


@tenant_ajax_required
@require_POST
def crear_turno_ajax(request):
    tenant = request.tenant
    cliente = get_object_or_404(
        Cliente, id=request.POST.get("cliente_id"), tenant=tenant
    )
    try:
        fecha_hora = ensure_aware(request.POST.get("fecha_hora"), tenant)
        nuevo_turno = Turno.objects.create(
            tenant=tenant,
            cliente=cliente,
            fecha_hora=fecha_hora,
            descripcion=request.POST.get("descripcion") or "",
        )
    except ValidationError as exc:
        return JsonResponse(
            {"success": False, "error": _validation_message(exc)}, status=400
        )
    _notificar(nuevo_turno, "creacion")
    return JsonResponse({"success": True, "mensaje": "¡Turno agendado correctamente!"})


@tenant_ajax_required
@require_POST
def crear_cliente_ajax(request):
    tenant = request.tenant
    cliente = Cliente.objects.create(
        tenant=tenant,
        nombre=(request.POST.get("nombre") or "").strip(),
        apellido=(request.POST.get("apellido") or "").strip(),
        telefono=(request.POST.get("telefono") or "").strip(),
        correo=(request.POST.get("correo") or "").strip() or None,
    )
    return JsonResponse(
        {
            "success": True,
            "cliente_id": cliente.id,
            "cliente_texto": f"{cliente.apellido}, {cliente.nombre}",
            "mensaje": "¡Cliente registrado con éxito!",
        }
    )


@tenant_ajax_required
@require_POST
def actualizar_cliente_ajax(request, cliente_id):
    tenant = request.tenant
    cliente = get_object_or_404(Cliente, id=cliente_id, tenant=tenant)
    cliente.nombre = (request.POST.get("nombre") or "").strip()
    cliente.apellido = (request.POST.get("apellido") or "").strip()
    cliente.telefono = (request.POST.get("telefono") or "").strip()
    cliente.correo = (request.POST.get("correo") or "").strip() or None
    cliente.save()
    return JsonResponse(
        {
            "success": True,
            "nombre_completo": f"{cliente.apellido}, {cliente.nombre}",
            "mensaje": "¡Datos del paciente actualizados!",
        }
    )


@tenant_ajax_required
@require_POST
def actualizar_turno_ajax(request, turno_id):
    tenant = request.tenant
    turno = get_object_or_404(Turno, id=turno_id, tenant=tenant)
    estado_anterior = turno.estado
    fecha_anterior = timezone.localtime(turno.fecha_hora).strftime("%Y-%m-%dT%H:%M")
    nueva_fecha = request.POST.get("fecha_hora")
    nuevo_estado = request.POST.get("estado")

    if nueva_fecha:
        try:
            turno.fecha_hora = ensure_aware(nueva_fecha, tenant)
        except ValidationError as exc:
            return JsonResponse(
                {"success": False, "error": _validation_message(exc)}, status=400
            )
    if "descripcion" in request.POST:
        turno.descripcion = request.POST.get("descripcion")
    if nuevo_estado:
        permitidos = {choice[0] for choice in Turno.ESTADOS}
        if nuevo_estado not in permitidos:
            return JsonResponse(
                {"success": False, "error": "Estado inválido."}, status=400
            )
        turno.estado = nuevo_estado

    if turno.estado in Turno.ESTADOS_ACTIVOS and (
        turno.estado == "reprogramado"
        or (nueva_fecha and nueva_fecha[:16] != fecha_anterior)
    ):
        turno.recordatorio_enviado = False
    turno.save()

    tipo_notificacion = None
    if turno.estado == "cancelado" and estado_anterior != "cancelado":
        tipo_notificacion = "cancelado"
    elif (turno.estado == "reprogramado" and estado_anterior != "reprogramado") or (
        nueva_fecha
        and nueva_fecha[:16] != fecha_anterior
        and turno.estado in Turno.ESTADOS_ACTIVOS
    ):
        tipo_notificacion = "reprogramado"
    if tipo_notificacion:
        _notificar(turno, tipo_notificacion)

    return JsonResponse({"success": True, "mensaje": "¡Turno actualizado con éxito!"})


@tenant_ajax_required
@require_POST
def eliminar_turno_ajax(request, turno_id):
    tenant = request.tenant
    turno = get_object_or_404(Turno, id=turno_id, tenant=tenant)
    turno.delete()
    return JsonResponse({"success": True, "mensaje": "Turno eliminado correctamente."})


@tenant_login_required
def configuracion(request):
    tenant = request.tenant
    profile, _created = UserProfile.objects.get_or_create(user=request.user)
    branding, _created = TenantBranding.objects.get_or_create(tenant=tenant)
    flags = tenant.flags_safe
    allow_visual = bool(flags and flags.enable_custom_branding)
    account_form = AccountForm(instance=request.user)
    password_form = PasswordChangeForm(request.user)
    branding_form = TenantBrandingForm(instance=branding, allow_visual=allow_visual)
    active_panel = "password" if profile.must_change_password else "cuenta"

    if request.method == "POST":
        action = request.POST.get("form")
        active_panel = action or active_panel
        if action == "password":
            password_form = PasswordChangeForm(request.user, request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                profile.must_change_password = False
                profile.save(update_fields=["must_change_password"])
                messages.success(request, "Contraseña actualizada.")
                return redirect("configuracion")
        elif action == "cuenta":
            account_form = AccountForm(request.POST, instance=request.user)
            if account_form.is_valid():
                account_form.save()
                messages.success(request, "Datos de acceso actualizados.")
                return redirect("configuracion")
        elif action == "branding":
            branding_form = TenantBrandingForm(
                request.POST,
                request.FILES,
                instance=branding,
                allow_visual=allow_visual,
            )
            if branding_form.is_valid():
                branding_form.save()
                messages.success(request, "Configuración del consultorio guardada.")
                return redirect("configuracion")

    period = current_billing_period(tenant)
    return render(
        request,
        "turnos/configuracion.html",
        {
            "tenant": tenant,
            "account_form": account_form,
            "password_form": password_form,
            "branding_form": branding_form,
            "allow_visual": allow_visual,
            "active_panel": active_panel,
            "whatsapp_usage": get_monthly_whatsapp_usage(tenant, period),
            "profile": profile,
        },
    )
