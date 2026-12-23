import json
import urllib.error
import urllib.request
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from apps.tenants.billing import current_billing_period, get_monthly_whatsapp_usage
from apps.tenants.models import MessageLog

__all__ = [
    "enviar_correo_turno",
    "enviar_whatsapp_turno",
    "get_monthly_whatsapp_usage",
]


def _formatear_fecha(fecha_hora, tenant):
    moment = fecha_hora
    if timezone.is_aware(moment):
        from apps.tenants.billing import tenant_zone

        moment = timezone.localtime(moment, timezone=tenant_zone(tenant))
    return moment.strftime("%d/%m/%Y a las %H:%M")


def _flags(turno):
    return turno.tenant.flags_safe


def _log_message(**kwargs):
    try:
        return MessageLog.objects.create(**kwargs)
    except Exception as exc:
        print(f"No se pudo registrar MessageLog: {exc}")
        return None


def _contenido(turno, tipo):
    cliente = turno.cliente
    tenant = turno.tenant
    negocio = tenant.name
    telefono = tenant.telefono
    fecha = _formatear_fecha(turno.fecha_hora, tenant)
    motivo = f"\nMotivo: {turno.descripcion}" if turno.descripcion else ""
    contacto = f"\nWhatsApp {telefono}" if telefono else ""

    textos = {
        "creacion": (
            f"Turno Agendado - {negocio}",
            (
                f"Hola {cliente.nombre},\n\n"
                f"Tu turno con {negocio} ha sido agendado exitosamente para el día {fecha}.{motivo}\n\n"
                f"¡Te esperamos!{contacto}"
            ),
            (
                f"Hola *{cliente.nombre}* 👋, te confirmamos tu turno en "
                f"*{negocio}* para el día *{fecha}*. ¡Te esperamos!{contacto}"
            ),
        ),
        "reprogramado": (
            f"Turno Reprogramado - {negocio}",
            (
                f"Hola {cliente.nombre},\n\n"
                f"Te informamos que tu turno en {negocio} fue reprogramado.\n"
                f"Nueva fecha y hora: {fecha}.{motivo}\n\n"
                f"Si tenés algún inconveniente con este horario, por favor comunicate con nosotros.{contacto}"
            ),
            (
                f"Hola *{cliente.nombre}* 🔄, te avisamos que tu turno en *{negocio}* "
                f"fue reprogramado para el día *{fecha}.{contacto}"
            ),
        ),
        "cancelado": (
            f"Turno Cancelado - {negocio}",
            (
                f"Hola {cliente.nombre},\n\n"
                f"Te avisamos que tu turno del día {fecha} en {negocio} ha sido cancelado.\n\n"
                f"Contactanos cuando quieras volver a agendar.{contacto}"
            ),
            (
                f"Hola *{cliente.nombre}* ❌, te informamos que tu turno del "
                f"*{fecha}* en *{negocio}* fue cancelado.{contacto}"
            ),
        ),
        "recordatorio": (
            f"Recordatorio de tu turno en {negocio}",
            (
                f"Hola {cliente.nombre},\n\n"
                f"Te recordamos que tenés un turno agendado para mañana {fecha} en {negocio}.{motivo}\n\n"
                f"¡Te esperamos!{contacto}"
            ),
            (
                f"Hola *{cliente.nombre}* ⏰, te recordamos tu turno para mañana "
                f"*{fecha}* en *{negocio}.{contacto}"
            ),
        ),
    }
    return textos.get(tipo)


def enviar_correo_turno(turno, tipo="creacion"):
    """Envía el correo si el flag del tenant lo permite. Nunca propaga el error."""
    try:
        cliente = turno.cliente
        flags = _flags(turno)
        if flags is not None and not flags.enable_email_auto:
            return False
        if not cliente.correo:
            return False
        contenido = _contenido(turno, tipo)
        if contenido is None:
            return False
        subject, message, _whatsapp = contenido
        period = current_billing_period(turno.tenant)
        try:
            send_mail(subject, message, None, [cliente.correo], fail_silently=False)
        except Exception as exc:
            _log_message(
                tenant=turno.tenant,
                appointment=turno,
                channel=MessageLog.CHANNEL_EMAIL,
                recipient=cliente.correo,
                template_name=tipo,
                status=MessageLog.STATUS_FAILED,
                error_detail=str(exc)[:2000],
                billable=False,
                billing_period=period,
            )
            print(f"Error al enviar correo: {exc}")
            return False
        _log_message(
            tenant=turno.tenant,
            appointment=turno,
            channel=MessageLog.CHANNEL_EMAIL,
            recipient=cliente.correo,
            template_name=tipo,
            status=MessageLog.STATUS_SENT,
            billable=False,
            billing_period=period,
        )
        return True
    except Exception as exc:
        print(f"Error inesperado en correo: {exc}")
        return False


def _whatsapp_api(recipient, body):
    token = getattr(settings, "WHATSAPP_API_TOKEN", "") or ""
    phone_id = getattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "") or ""
    if not token or not phone_id:
        return None, "not_configured"
    url = getattr(settings, "WHATSAPP_API_URL", "") or (
        f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    )
    payload = {
        "messaging_product": "whatsapp",
        "to": "".join(ch for ch in recipient if ch.isdigit()),
        "type": "text",
        "text": {"body": body},
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:2000]
        return None, detail or str(exc)
    except Exception as exc:
        return None, str(exc)
    messages = data.get("messages") or []
    provider_id = messages[0].get("id", "") if messages else ""
    return provider_id or "sent", None


def enviar_whatsapp_turno(turno, tipo="creacion"):
    """Envía WhatsApp si el flag está activo. El fallo no cancela el turno."""
    try:
        cliente = turno.cliente
        flags = _flags(turno)
        if flags is not None and not flags.enable_whatsapp_auto:
            return False
        if not cliente.telefono:
            return False
        contenido = _contenido(turno, tipo)
        if contenido is None:
            return False
        _subject, _message, mensaje = contenido
        period = current_billing_period(turno.tenant)
        provider_id, error = _whatsapp_api(cliente.telefono, mensaje)
        if error == "not_configured":
            print(f"\n--- [WHATSAPP API SIMULADOR ({tipo.upper()})] ---")
            print(f"Para: {cliente.telefono} ({cliente.nombre} {cliente.apellido})")
            print(f"Mensaje: {mensaje}")
            print("----------------------------------\n")
            _log_message(
                tenant=turno.tenant,
                appointment=turno,
                channel=MessageLog.CHANNEL_WHATSAPP,
                recipient=cliente.telefono,
                template_name=tipo,
                provider_message_id="simulated",
                status=MessageLog.STATUS_SENT,
                billable=False,
                billing_period=period,
            )
            return True
        if error:
            _log_message(
                tenant=turno.tenant,
                appointment=turno,
                channel=MessageLog.CHANNEL_WHATSAPP,
                recipient=cliente.telefono,
                template_name=tipo,
                status=MessageLog.STATUS_FAILED,
                error_detail=error[:2000],
                billable=False,
                billing_period=period,
            )
            print(f"Error al enviar WhatsApp: {error}")
            return False
        _log_message(
            tenant=turno.tenant,
            appointment=turno,
            channel=MessageLog.CHANNEL_WHATSAPP,
            recipient=cliente.telefono,
            template_name=tipo,
            provider_message_id=provider_id,
            status=MessageLog.STATUS_SENT,
            billable=True,
            unit_cost_usd=Decimal(str(getattr(settings, "WHATSAPP_UNIT_COST_USD", "0.005"))),
            unit_cost_ars=Decimal(str(getattr(settings, "WHATSAPP_UNIT_COST_ARS", "0"))),
            billing_period=period,
        )
        return True
    except Exception as exc:
        print(f"Error inesperado en WhatsApp: {exc}")
        return False
