import calendar
from dataclasses import dataclass
from datetime import date

from django.utils import timezone

from .models import Band, BandMember, BandSpecialDate


@dataclass(frozen=True)
class UpcomingDateRow:
    date_label: str
    event: str


def _format_month_day(month: int, day: int) -> str:
    return f"{calendar.month_abbr[month]} {day}"


def upcoming_dates(band: Band, today: date | None = None) -> list[UpcomingDateRow]:
    if today is None:
        today = timezone.localdate()

    today_md = (today.month, today.day)
    items: list[tuple[tuple[int, int, int, str, str], UpcomingDateRow]] = []

    members = (
        BandMember.objects.filter(
            user__is_active=True,
            bandmembership__band=band,
            bandmembership__is_active=True,
            birthday__isnull=False,
        )
        .select_related("user")
        .distinct()
    )
    for member in members:
        month, day = member.birthday.month, member.birthday.day
        event = f"{member}'s Birthday"
        year_offset = 0 if (month, day) >= today_md else 1
        sort_key = (year_offset, month, day, event.casefold(), event)
        items.append((sort_key, UpcomingDateRow(_format_month_day(month, day), event)))

    for special in BandSpecialDate.objects.filter(band=band):
        month, day = special.date.month, special.date.day
        event = special.description
        year_offset = 0 if (month, day) >= today_md else 1
        sort_key = (year_offset, month, day, event.casefold(), event)
        items.append((sort_key, UpcomingDateRow(_format_month_day(month, day), event)))

    items.sort(key=lambda pair: pair[0])
    return [row for _, row in items]
