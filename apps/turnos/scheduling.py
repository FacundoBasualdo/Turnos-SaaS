from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.tenants.billing import tenant_zone


def ensure_aware(value, tenant):
    """Interpreta un datetime-local naive en la zona del tenant y lo deja aware."""
    if isinstance(value, str):
        raw = value.strip()
        parsed = parse_datetime(raw)
        if parsed is None and len(raw) == 16:
            parsed = parse_datetime(raw + ":00")
        if parsed is None:
            raise ValidationError("La fecha y hora no son válidas.")
        value = parsed
    if value is None:
        raise ValidationError("La fecha y hora son obligatorias.")
    zone = tenant_zone(tenant)
    if timezone.is_naive(value):
        value = timezone.make_aware(value, zone)
    return value.astimezone(zone)
