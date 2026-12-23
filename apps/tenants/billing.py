from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Sum
from django.utils import timezone
from zoneinfo import ZoneInfo

from .models import MessageLog


def tenant_zone(tenant):
    name = getattr(tenant, "timezone", None) or settings.TIME_ZONE
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo(settings.TIME_ZONE)


def current_billing_period(tenant, when=None):
    moment = when or timezone.now()
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, tenant_zone(tenant))
    local = timezone.localtime(moment, timezone=tenant_zone(tenant))
    return local.strftime("%Y-%m")


def get_monthly_whatsapp_usage(tenant, billing_period):
    """Consumo facturable de WhatsApp de un cliente en un período YYYY-MM."""
    qs = MessageLog.objects.filter(
        tenant=tenant,
        channel=MessageLog.CHANNEL_WHATSAPP,
        billable=True,
        billing_period=billing_period,
        status__in=[MessageLog.STATUS_SENT, MessageLog.STATUS_DELIVERED],
    )
    totals = qs.aggregate(
        messages=Count("id"),
        total_usd=Sum("unit_cost_usd"),
        total_ars=Sum("unit_cost_ars"),
    )
    return {
        "tenant_id": tenant.pk,
        "billing_period": billing_period,
        "messages": totals["messages"] or 0,
        "total_usd": totals["total_usd"] or Decimal("0"),
        "total_ars": totals["total_ars"] or Decimal("0"),
    }
