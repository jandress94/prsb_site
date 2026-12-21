# Upcoming Birthdays & Special Dates Report Design

## Overview

Add a band-scoped, login-required report at `/bands/<slug>/reports/upcoming-dates/` (`band:upcoming_dates`) that lists every active band member's birthday and every `BandSpecialDate` for the current band over the coming year, sorted from soonest (starting with today) to most remote.

## Architecture

Follow the existing report module pattern (`prsb/band/dietary_restrictions.py`, `prsb/band/missing_parts.py`):

- **Helper module**: `prsb/band/upcoming_dates.py`
  - `UpcomingDateRow` frozen dataclass with `date_label: str` and `event: str`.
  - `upcoming_dates(band: Band, today: date | None = None) -> list[UpcomingDateRow]`
- **View**: `UpcomingDatesView(BandScopedMixin, LoginRequiredMixin, generic.TemplateView)` in `prsb/band/views.py`.
- **URL**: `bands/<slug:slug>/reports/upcoming-dates/` named `upcoming_dates` in `prsb/band/urls.py`.
- **Template**: `prsb/band/templates/band/upcoming_dates.html`.
- **Reports index**: Add link in `prsb/band/templates/band/reports.html`.

## Data & Scoping

- **Band scope**: Only records belonging to `self.band` (provided by `BandScopedMixin`).
- **Birthdays**: `BandMember` rows where:
  - `user__is_active=True`
  - `bandmembership__band=band`
  - `bandmembership__is_active=True`
  - `birthday__isnull=False`
  - Event label: `f"{member}'s Birthday"` (using `BandMember.__str__`, which returns `user.get_full_name()`).
- **Special dates**: `BandSpecialDate.objects.filter(band=band)`
  - Event label: `special.description`.
- **Authentication**: `LoginRequiredMixin` redirects unauthenticated requests to the login page.

## Rolling-Year Sorting & Edge Cases

- Reference date defaults to `timezone.localdate()` when `today` is not passed.
- Each `YearlessDate` has `(month, day)`.
- Compute sort key `(year_offset, month, day, event.lower(), event)`:
  - `year_offset = 0` if `(month, day) >= (today.month, today.day)` else `1`.
  - Today's events get `year_offset = 0` and appear first.
  - Dates earlier in the calendar year than `today` get `year_offset = 1` and wrap to the end of the 1-year window.
  - Same-date ties sort case-insensitively alphabetically by event label.
- **Leap day (Feb 29)**: Because sorting compares `(year_offset, month, day)` directly without constructing `datetime.date(year, month, day)`, Feb 29 never raises `ValueError` in non-leap years and naturally sorts between Feb 28 and Mar 1, displayed as `Feb 29`.
- **Date formatting**: Format `(month, day)` as abbreviated month name and unpadded day, e.g. `Dec 25`, `Feb 9`, `Feb 29`.

## Template

`prsb/band/templates/band/upcoming_dates.html` extends `band/base.html`:
- Breadcrumb: `> Reports > Upcoming Birthdays & Special Dates`
- Heading: `Upcoming Birthdays & Special Dates`
- 2-column table: `Date` | `Event`
- Empty state: `No upcoming birthdays or special dates`

## Testing

Add unit and view tests in `prsb/band/tests.py`:
- Unauthenticated request redirects to login.
- Authenticated request returns 200 and renders rows in order.
- Band scoping excludes other bands' members and special dates.
- Inactive users (`user.is_active=False`) and inactive memberships (`bandmembership.is_active=False`) are excluded.
- Members with `birthday=None` are excluded.
- Today's date appears first.
- Year wrap-around (e.g. `today=Dec 21`: Dec 25 comes before Jan 5, which comes before Dec 20).
- Feb 29 sorts between Feb 28 and Mar 1 in a non-leap year without error and displays `Feb 29`.
- Same-day events sort alphabetically.
- Empty state renders when no birthdays or special dates exist.
- Reports index page links to `band:upcoming_dates`.
