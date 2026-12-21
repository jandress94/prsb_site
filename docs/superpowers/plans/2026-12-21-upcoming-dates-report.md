# Upcoming Birthdays & Special Dates Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a band-scoped, login-required report at `/bands/<slug>/reports/upcoming-dates/` listing active members' birthdays and the band's special dates over the coming year, sorted soonest to most remote.

**Architecture:** `upcoming_dates(band, today=None)` in `prsb/band/upcoming_dates.py` loads active band members with birthdays and `BandSpecialDate` rows for the band, computes a rolling-year sort key starting from `today`, and returns sorted `UpcomingDateRow` frozen dataclasses. A thin `UpcomingDatesView(BandScopedMixin, LoginRequiredMixin, generic.TemplateView)` renders the rows in a 2-column table (`Date`, `Event`).

**Tech Stack:** Django 5, `djangoyearlessdate` (`YearlessDate`), `BandScopedMixin`, `LoginRequiredMixin`, `TemplateView`, Django `TestCase`.

## Global Constraints

- Route: `bands/<slug:slug>/reports/upcoming-dates/` named `upcoming_dates` in `prsb/band/urls.py`.
- Login required: `LoginRequiredMixin` redirects unauthenticated users to login.
- Band-scoped: only active members of `self.band` and `BandSpecialDate` records for `self.band`.
- Active members: `user__is_active=True`, `bandmembership__band=band`, `bandmembership__is_active=True`, `birthday__isnull=False`.
- Event labels: `f"{member}'s Birthday"` for birthdays; `special.description` for special dates.
- Reference date defaults to `timezone.localdate()` when `today` is not provided.
- Sort key: `(year_offset, month, day, event.lower(), event)` where `year_offset = 0` if `(month, day) >= (today.month, today.day)` else `1`.
- Leap day (`Feb 29`) sorts between `Feb 28` and `Mar 1` in non-leap years without raising `ValueError`, displayed as `Feb 29`.
- Date format: abbreviated month name + unpadded day (e.g. `Dec 25`, `Feb 9`, `Feb 29`).
- Template: `prsb/band/templates/band/upcoming_dates.html` with 2 columns (`Date`, `Event`) and empty state `No upcoming birthdays or special dates`.
- Reports index (`prsb/band/templates/band/reports.html`) links to `band:upcoming_dates` with a login-required note.

---

## File Structure

| File | Responsibility |
|------|----------------|
| `prsb/band/upcoming_dates.py` | `UpcomingDateRow` dataclass and `upcoming_dates(band, today=None)` helper |
| `prsb/band/views.py` | `UpcomingDatesView` |
| `prsb/band/urls.py` | `bands/<slug:slug>/reports/upcoming-dates/` named `upcoming_dates` |
| `prsb/band/templates/band/upcoming_dates.html` | 2-column report table and empty state |
| `prsb/band/templates/band/reports.html` | Reports hub link |
| `prsb/band/tests.py` | Unit tests for `upcoming_dates` and view tests for `UpcomingDatesView` |

---

### Task 1: Upcoming Dates Helper Module

**Files:**
- Create: `prsb/band/upcoming_dates.py`
- Modify: `prsb/band/tests.py` (append `UpcomingDatesQueryTestCase` at end of file)
- Test: `prsb/band/tests.py`

**Interfaces:**
- Consumes: `Band`, `BandMember`, `BandSpecialDate` from `band.models`; `YearlessDate` from `djangoyearlessdate.helpers`.
- Produces:
  - `UpcomingDateRow(date_label: str, event: str)` frozen dataclass
  - `upcoming_dates(band: Band, today: date | None = None) -> list[UpcomingDateRow]`

- [ ] **Step 1: Write the failing unit tests**

Append to `prsb/band/tests.py`:

```python
class UpcomingDatesQueryTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.prsb = Band.objects.get(slug="prsb")
        cls.other = Band.objects.create(name="Other Band", slug="other-upcoming")
        cls.empty = Band.objects.create(name="Empty Band", slug="empty-upcoming")

        def make_member(username, first, last, birthday, *, band=cls.prsb, user_active=True, membership_active=True):
            user = User.objects.create_user(
                username=username, first_name=first, last_name=last, is_active=user_active,
            )
            member = user.bandmember
            member.birthday = birthday
            member.save()
            BandMembership.objects.create(band=band, member=member, is_active=membership_active)
            return member

        from djangoyearlessdate.helpers import YearlessDate

        make_member("ud_today", "Today", "Member", YearlessDate(21, 12))
        make_member("ud_xmas", "Chris", "Mas", YearlessDate(25, 12))
        make_member("ud_jan", "Jan", "Uary", YearlessDate(5, 1))
        make_member("ud_feb28", "Feb", "Eight", YearlessDate(28, 2))
        make_member("ud_leap", "Leap", "Day", YearlessDate(29, 2))
        make_member("ud_mar1", "Mar", "First", YearlessDate(1, 3))
        make_member("ud_prev", "Dec", "Twenty", YearlessDate(20, 12))
        make_member("ud_none", "No", "Bday", None)
        make_member("ud_inactive_user", "Inactive", "User", YearlessDate(22, 12), user_active=False)
        make_member("ud_inactive_mem", "Inactive", "Mem", YearlessDate(23, 12), membership_active=False)
        make_member("ud_other", "Other", "Band", YearlessDate(24, 12), band=cls.other)

        BandSpecialDate.objects.create(band=cls.prsb, date=YearlessDate(25, 12), description="Band Holiday")
        BandSpecialDate.objects.create(band=cls.other, date=YearlessDate(26, 12), description="Other Holiday")

    def test_rolling_year_sort_filtering_and_leap_day(self):
        from datetime import date
        from band.upcoming_dates import UpcomingDateRow, upcoming_dates

        rows = upcoming_dates(self.prsb, today=date(2026, 12, 21))
        self.assertEqual(
            rows,
            [
                UpcomingDateRow("Dec 21", "Today Member's Birthday"),
                UpcomingDateRow("Dec 25", "Band Holiday"),
                UpcomingDateRow("Dec 25", "Chris Mas's Birthday"),
                UpcomingDateRow("Jan 5", "Jan Uary's Birthday"),
                UpcomingDateRow("Feb 28", "Feb Eight's Birthday"),
                UpcomingDateRow("Feb 29", "Leap Day's Birthday"),
                UpcomingDateRow("Mar 1", "Mar First's Birthday"),
                UpcomingDateRow("Dec 20", "Dec Twenty's Birthday"),
            ],
        )

    def test_empty_band_returns_empty_list(self):
        from datetime import date
        from band.upcoming_dates import upcoming_dates

        self.assertEqual(upcoming_dates(self.empty, today=date(2026, 12, 21)), [])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `poetry run python prsb/manage.py test band.tests.UpcomingDatesQueryTestCase`
Expected: FAIL with `ModuleNotFoundError: No module named 'band.upcoming_dates'`

- [ ] **Step 3: Write `prsb/band/upcoming_dates.py`**

Create `prsb/band/upcoming_dates.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `poetry run python prsb/manage.py test band.tests.UpcomingDatesQueryTestCase`
Expected: PASS (2 tests OK)

- [ ] **Step 5: Commit**

```bash
git add prsb/band/upcoming_dates.py prsb/band/tests.py
git commit -m "feat: add upcoming dates report query helper"
```

---

### Task 2: View, URL, Template, and Reports Hub Link

**Files:**
- Modify: `prsb/band/views.py` (import `upcoming_dates`, add `UpcomingDatesView` after `DietaryRestrictionsView`)
- Modify: `prsb/band/urls.py` (add `upcoming_dates` route under `reports/`)
- Create: `prsb/band/templates/band/upcoming_dates.html`
- Modify: `prsb/band/templates/band/reports.html` (add link to `band:upcoming_dates`)
- Modify: `prsb/band/tests.py` (append `UpcomingDatesViewTestCase` at end of file)
- Test: `prsb/band/tests.py`

**Interfaces:**
- Consumes: `upcoming_dates(band: Band, today: date | None = None) -> list[UpcomingDateRow]` from `band.upcoming_dates`.
- Produces:
  - URL name `band:upcoming_dates` at `bands/<slug:slug>/reports/upcoming-dates/`
  - `UpcomingDatesView` setting `context["rows"]`

- [ ] **Step 1: Write the failing view tests**

Append to `prsb/band/tests.py`:

```python
class UpcomingDatesViewTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        from djangoyearlessdate.helpers import YearlessDate

        cls.prsb = Band.objects.get(slug="prsb")
        cls.empty = Band.objects.create(name="Empty Upcoming View", slug="empty-upcoming-view")
        cls.user = User.objects.create_user(
            username="ud_view_user", password="pw", first_name="Alex", last_name="Pan",
        )
        cls.user.bandmember.birthday = YearlessDate(25, 12)
        cls.user.bandmember.save()
        BandMembership.objects.create(band=cls.prsb, member=cls.user.bandmember)
        BandSpecialDate.objects.create(
            band=cls.prsb, date=YearlessDate(1, 1), description="New Year Jam",
        )

    def test_anonymous_redirects_to_login(self):
        url = reverse("band:upcoming_dates", kwargs={"slug": PRSB_SLUG})
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("band:login"), resp["Location"])

    def test_authenticated_renders_rows(self):
        self.client.force_login(self.user)
        url = reverse("band:upcoming_dates", kwargs={"slug": PRSB_SLUG})
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Upcoming Birthdays &amp; Special Dates")
        self.assertContains(resp, "Dec 25")
        self.assertContains(resp, "Alex Pan&#x27;s Birthday")
        self.assertContains(resp, "Jan 1")
        self.assertContains(resp, "New Year Jam")

    def test_empty_band_shows_empty_state(self):
        self.client.force_login(self.user)
        url = reverse("band:upcoming_dates", kwargs={"slug": self.empty.slug})
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No upcoming birthdays or special dates")

    def test_reports_hub_links_to_upcoming_dates(self):
        resp = self.client.get(reverse("band:reports", kwargs={"slug": PRSB_SLUG}))
        self.assertContains(resp, reverse("band:upcoming_dates", kwargs={"slug": PRSB_SLUG}))
        self.assertContains(resp, "Upcoming Birthdays &amp; Special Dates")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `poetry run python prsb/manage.py test band.tests.UpcomingDatesViewTestCase`
Expected: FAIL with `NoReverseMatch: Reverse for 'upcoming_dates' not found`

- [ ] **Step 3: Add view, URL, template, and hub link**

In `prsb/band/views.py`, add import near `from .missing_parts import get_missing_parts`:

```python
from .upcoming_dates import upcoming_dates
```

And add `UpcomingDatesView` right after `DietaryRestrictionsView`:

```python
class UpcomingDatesView(BandScopedMixin, LoginRequiredMixin, generic.TemplateView):
    template_name = "band/upcoming_dates.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["rows"] = upcoming_dates(self.band)
        return context
```

In `prsb/band/urls.py`, add after `missing_parts`:

```python
    path(
        "bands/<slug:slug>/reports/upcoming-dates/",
        views.UpcomingDatesView.as_view(),
        name="upcoming_dates",
    ),
```

Create `prsb/band/templates/band/upcoming_dates.html`:

```html
{% extends "band/base.html" %}
{% block title %}Upcoming Birthdays &amp; Special Dates | PRSB{% endblock %}
{% block nav %}
    > <a href="{% url 'band:reports' band.slug %}">Reports</a>
    > Upcoming Birthdays &amp; Special Dates
{% endblock %}
{% block content %}
    <h2>Upcoming Birthdays &amp; Special Dates</h2>
    <table>
        <thead>
            <tr><th>Date</th><th>Event</th></tr>
        </thead>
        <tbody>
            {% for row in rows %}
                <tr>
                    <td>{{ row.date_label }}</td>
                    <td>{{ row.event }}</td>
                </tr>
            {% empty %}
                <tr><td colspan="2">No upcoming birthdays or special dates</td></tr>
            {% endfor %}
        </tbody>
    </table>
{% endblock %}
```

In `prsb/band/templates/band/reports.html`, add list item inside `<ul>`:

```html
    <li><a href="{% url 'band:upcoming_dates' band.slug %}">Upcoming Birthdays &amp; Special Dates</a> — upcoming member birthdays and band special dates for the next year (login required; personal information)</li>
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run python prsb/manage.py test band.tests.UpcomingDatesQueryTestCase band.tests.UpcomingDatesViewTestCase`
Expected: PASS (6 tests OK)

Run full test suite: `poetry run python prsb/manage.py test band`
Expected: PASS (all tests OK)

- [ ] **Step 5: Commit**

```bash
git add prsb/band/views.py prsb/band/urls.py prsb/band/templates/band/upcoming_dates.html prsb/band/templates/band/reports.html prsb/band/tests.py
git commit -m "feat: add upcoming birthdays and special dates report"
```
