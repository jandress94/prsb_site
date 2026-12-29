# Create Band Member Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a login-required page at `/members/create/` that creates a user, band member details, and band memberships in one submission, and reorganize the home page into Bands, Instruments, and Admin sections with Admin visible only when logged in.

**Architecture:** New `BandMemberCreateForm(UserCreationForm)` in `prsb/band/forms.py` takes the user fields, generated `BandMember` model fields, and an active-bands multiple-choice field; its `save()` runs in one `transaction.atomic()` block, saves the user (`is_active=True`, never staff), updates the `BandMember` row created by the existing `post_save` signal, and links selected bands via `link_member`. A thin `MemberCreateView(LoginRequiredMixin, SuccessMessageMixin, CreateView)` renders it at the non-band-scoped URL `members/create/` and redirects back to a blank form with a success message.

**Tech Stack:** Django 5.1, `UserCreationForm`, `LoginRequiredMixin`, `SuccessMessageMixin`, TinyMCE widget (from the `BandMember.bio` model field), `djangoyearlessdate` `YearlessDateSelect` widget, Django `TestCase`.

## Global Constraints

- Route: `members/create/` named `member_create` in `prsb/band/urls.py`; not band-scoped because a member can join several bands.
- Login required: `LoginRequiredMixin` redirects unauthenticated GET and POST requests to login.
- Any logged-in user can use the page; the site has no roles yet, restricting is future work.
- Created users always have `is_active=True`, `is_staff=False`, `is_superuser=False`; the form never exposes staff/superuser fields.
- Required user fields: username, password + confirmation, first name, last name. Email is optional.
- Band member fields (all optional, generated from the `BandMember` model to match profile validation): `phone_number`, `emergency_contact_name`, `emergency_contact_phone`, `bio`, `birthday`, `dietary_restrictions`, `tshirt_size`.
- Password validation uses the configured `AUTH_PASSWORD_VALIDATORS`.
- Band choices are active bands only; inactive bands are not offered and are rejected if posted.
- Zero, one, or many bands may be selected; selected bands get an active `BandMembership` via existing `link_member` in `prsb/band/linking.py`.
- Saving is atomic: user + `BandMember` update + memberships all succeed or none persist. Update the signal-created `BandMember`; never create a second row.
- Success redirects to a blank create form with message `Created <full name>.`
- Template: `prsb/band/templates/band/member_create_form.html` extends `band/base.html`, breadcrumb `Home > Create Band Member`, messages above the form, fieldsets User / Band Member / Band Membership, `{{ form.media }}` for TinyMCE.
- Home page (`prsb/band/templates/band/home.html`): headed sections Bands, Instruments, and Admin; Admin section and its two links render only when `user.is_authenticated`.
- No model changes and no migrations.

---

## File Structure

| File | Responsibility |
| --- | --- |
| `prsb/band/forms.py` | New. `BandMemberCreateForm` and `MEMBER_FIELDS` |
| `prsb/band/views.py` | `MemberCreateView` after `ProfileUpdateView`; new imports |
| `prsb/band/urls.py` | `members/create/` named `member_create` |
| `prsb/band/templates/band/member_create_form.html` | New. Fieldset form with messages and TinyMCE media |
| `prsb/band/templates/band/home.html` | Bands / Instruments / Admin sections, Admin gated on login |
| `prsb/band/tests.py` | `MemberCreateFormTestCase`, `MemberCreateViewTestCase`, and one updated assertion in `BandRoutingTestCase` |

Verified posting formats used by the tests below: birthday posts as `birthday_0` (day) and `birthday_1` (month); phone numbers need international format, e.g. `+14155550100` (national format such as `415-555-0100` is rejected by the existing `PhoneNumberField`).

---

### Task 1: Band Member Create Form

**Files:**
- Create: `prsb/band/forms.py`
- Modify: `prsb/band/tests.py` (append `MemberCreateFormTestCase` at end of file)
- Test: `prsb/band/tests.py`

**Interfaces:**
- Consumes: `UserCreationForm`; `Band`, `BandMember` from `band.models`; `link_member(band, member)` from `band.linking`.
- Produces: `BandMemberCreateForm` with fields `username`, `first_name`, `last_name`, `email`, `password1`, `password2`, `phone_number`, `emergency_contact_name`, `emergency_contact_phone`, `bio`, `birthday`, `dietary_restrictions`, `tshirt_size`, `bands`; `save(commit=True)` returns the created `User` and creates its memberships.

- [ ] **Step 1: Write the failing form tests**

Append to `prsb/band/tests.py`:

```python
class MemberCreateFormTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.prsb = Band.objects.get(slug="prsb")
        cls.other = Band.objects.create(name="Other Create Band", slug="other-create-band")
        cls.inactive = Band.objects.create(
            name="Inactive Create Band", slug="inactive-create-band", is_active=False,
        )

    def _data(self, **overrides):
        data = {
            "username": "newmember1",
            "first_name": "New",
            "last_name": "Member",
            "email": "new@example.com",
            "password1": "BlueRiver42!x",
            "password2": "BlueRiver42!x",
            "phone_number": "+14155550100",
            "emergency_contact_name": "Pat Example",
            "emergency_contact_phone": "+14155550101",
            "bio": "<p>Plays trumpet.</p>",
            "birthday_0": "25",
            "birthday_1": "12",
            "dietary_restrictions": "No nuts",
            "tshirt_size": "L",
            "bands": [str(self.prsb.pk), str(self.other.pk)],
        }
        data.update(overrides)
        return data

    def test_valid_form_saves_user_member_and_bands(self):
        form = BandMemberCreateForm(data=self._data())
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()

        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password("BlueRiver42!x"))
        self.assertEqual(BandMember.objects.filter(user=user).count(), 1)

        member = user.bandmember
        self.assertEqual(str(member.phone_number), "(415) 555-0100")
        self.assertEqual(member.emergency_contact_name, "Pat Example")
        self.assertEqual(str(member.emergency_contact_phone), "(415) 555-0101")
        self.assertEqual(member.bio, "<p>Plays trumpet.</p>")
        self.assertEqual(member.birthday, YearlessDate(25, 12))
        self.assertEqual(member.dietary_restrictions, "No nuts")
        self.assertEqual(member.tshirt_size, "L")

        memberships = BandMembership.objects.filter(member=member)
        self.assertEqual({m.band for m in memberships}, {self.prsb, self.other})
        self.assertTrue(all(m.is_active for m in memberships))

    def test_zero_bands_allowed(self):
        form = BandMemberCreateForm(data=self._data(bands=[]))
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertEqual(BandMembership.objects.filter(member=user.bandmember).count(), 0)

    def test_names_required(self):
        for field in ("first_name", "last_name"):
            form = BandMemberCreateForm(data=self._data(**{field: ""}))
            self.assertFalse(form.is_valid())
            self.assertIn(field, form.errors)

    def test_duplicate_username_invalid(self):
        User.objects.create_user(username="newmember1", first_name="Old", last_name="User")
        form = BandMemberCreateForm(data=self._data())
        self.assertFalse(form.is_valid())
        self.assertIn("username", form.errors)
        self.assertEqual(User.objects.filter(username="newmember1").count(), 1)

    def test_mismatched_and_weak_passwords_invalid(self):
        form = BandMemberCreateForm(data=self._data(password2="BlueRiver42!y"))
        self.assertFalse(form.is_valid())
        self.assertIn("password2", form.errors)

        form = BandMemberCreateForm(
            data=self._data(username="weakpwuser", password1="123", password2="123"),
        )
        self.assertFalse(form.is_valid())
        self.assertIn("password2", form.errors)

    def test_inactive_band_not_offered_and_rejected(self):
        form = BandMemberCreateForm(data=self._data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn(self.inactive, form.fields["bands"].queryset)
        self.assertIn(self.prsb, form.fields["bands"].queryset)

        form = BandMemberCreateForm(data=self._data(bands=[str(self.inactive.pk)]))
        self.assertFalse(form.is_valid())
        self.assertIn("bands", form.errors)
        self.assertFalse(User.objects.filter(username="newmember1").exists())

    def test_invalid_phone_invalid(self):
        form = BandMemberCreateForm(data=self._data(phone_number="not-a-phone"))
        self.assertFalse(form.is_valid())
        self.assertIn("phone_number", form.errors)

    def test_link_failure_rolls_back_user(self):
        from unittest.mock import patch

        form = BandMemberCreateForm(data=self._data())
        self.assertTrue(form.is_valid(), form.errors)
        with patch("band.forms.link_member", side_effect=RuntimeError("link broke")):
            with self.assertRaises(RuntimeError):
                form.save()
        self.assertFalse(User.objects.filter(username="newmember1").exists())
        self.assertFalse(BandMember.objects.filter(user__username="newmember1").exists())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `poetry run python prsb/manage.py test band.tests.MemberCreateFormTestCase`
Expected: FAIL with `NameError: name 'BandMemberCreateForm' is not defined` (the module does not exist yet; do not add an import shim)

- [ ] **Step 3: Write `prsb/band/forms.py`**

Create `prsb/band/forms.py`:

```python
from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.db import transaction

from .linking import link_member
from .models import Band, BandMember

MEMBER_FIELDS = [
    "phone_number",
    "emergency_contact_name",
    "emergency_contact_phone",
    "bio",
    "birthday",
    "dietary_restrictions",
    "tshirt_size",
]


def _member_field(name):
    return BandMember._meta.get_field(name).formfield(required=False)


class BandMemberCreateForm(UserCreationForm):
    first_name = forms.CharField(max_length=150, required=True)
    last_name = forms.CharField(max_length=150, required=True)
    email = forms.EmailField(required=False)
    phone_number = _member_field("phone_number")
    emergency_contact_name = _member_field("emergency_contact_name")
    emergency_contact_phone = _member_field("emergency_contact_phone")
    bio = _member_field("bio")
    birthday = _member_field("birthday")
    dietary_restrictions = _member_field("dietary_restrictions")
    tshirt_size = _member_field("tshirt_size")
    bands = forms.ModelMultipleChoiceField(
        queryset=Band.objects.filter(is_active=True),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_active = True
        user.is_staff = False
        user.is_superuser = False
        if not commit:
            return user
        with transaction.atomic():
            user.save()
            member = user.bandmember
            for name in MEMBER_FIELDS:
                setattr(member, name, self.cleaned_data[name])
            member.save()
            for band in self.cleaned_data["bands"]:
                link_member(band, member)
        return user
```

Notes for implementer:
- `super().save(commit=False)` comes from `BaseUserCreationForm.save`, which already hashes the password via `set_password_and_save(commit=False)`. Do not set the password again.
- `user.save()` fires the existing `post_save` signal in `band/models.py`, which creates the `BandMember`; update that row via `user.bandmember`, do not create another.
- Declared `first_name`/`last_name` override the model fields (blank on `User`) so both are required.
- `bands` and the member fields are declared (non-model) fields; they appear on the form regardless of `Meta.fields`.

- [ ] **Step 4: Run test to verify it passes**

Run: `poetry run python prsb/manage.py test band.tests.MemberCreateFormTestCase`
Expected: PASS (8 tests OK)

- [ ] **Step 5: Commit**

```bash
git add prsb/band/forms.py prsb/band/tests.py
git commit -m "feat: add band member create form"
```

---

### Task 2: Create Page View, URL, Template, and Home Page Sections

**Files:**
- Modify: `prsb/band/views.py` (imports; `MemberCreateView` after `ProfileUpdateView`)
- Modify: `prsb/band/urls.py` (add `member_create` route after the password-change routes, before `instruments/`)
- Create: `prsb/band/templates/band/member_create_form.html`
- Modify: `prsb/band/templates/band/home.html` (replace whole content block)
- Modify: `prsb/band/tests.py` (append `MemberCreateViewTestCase`; update one assertion in `BandRoutingTestCase.test_home_lists_the_band_and_global_links`)
- Test: `prsb/band/tests.py`

**Interfaces:**
- Consumes: `BandMemberCreateForm` from `band.forms` (Task 1).
- Produces: URL name `band:member_create` at `members/create/`; `MemberCreateView` redirecting to itself with `Created <full name>.`

- [ ] **Step 1: Write the failing view tests and update the routing test**

In `BandRoutingTestCase.test_home_lists_the_band_and_global_links`, replace this line:

```python
        self.assertContains(response, reverse("admin:index"))
```

with:

```python
        self.assertNotContains(response, reverse("admin:index"))
```

(The anonymous home page no longer shows the Admin section; the logged-in case is covered by `MemberCreateViewTestCase` below. Leave the later `assertNotContains(band_home, reverse("admin:index"))` line untouched.)

Append to `prsb/band/tests.py`:

```python
class MemberCreateViewTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.prsb = Band.objects.get(slug="prsb")
        cls.other = Band.objects.create(name="Other View Band", slug="other-view-band")
        cls.inactive = Band.objects.create(
            name="Inactive View Band", slug="inactive-view-band", is_active=False,
        )
        cls.creator = User.objects.create_user(
            username="creator1", password="BlueRiver42!x",
            first_name="Casey", last_name="Creator",
        )
        cls.url = reverse("band:member_create")

    def _data(self, **overrides):
        data = {
            "username": "createdmember",
            "first_name": "Created",
            "last_name": "Member",
            "email": "created@example.com",
            "password1": "BlueRiver42!x",
            "password2": "BlueRiver42!x",
            "phone_number": "+14155550100",
            "emergency_contact_name": "Pat Example",
            "emergency_contact_phone": "+14155550101",
            "bio": "<p>Plays trumpet.</p>",
            "birthday_0": "25",
            "birthday_1": "12",
            "dietary_restrictions": "No nuts",
            "tshirt_size": "L",
            "bands": [str(self.prsb.pk), str(self.other.pk)],
        }
        data.update(overrides)
        return data

    def test_anonymous_get_redirects_to_login(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("band:login"), resp["Location"])

    def test_anonymous_post_redirects_and_creates_nothing(self):
        resp = self.client.post(self.url, self._data())
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("band:login"), resp["Location"])
        self.assertFalse(User.objects.filter(username="createdmember").exists())

    def test_logged_in_nonstaff_get_shows_one_form(self):
        self.client.force_login(self.creator)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Create Band Member")
        for field_name in ("username", "password1", "password2", "first_name", "last_name", "email", "bio"):
            self.assertContains(resp, f'id="id_{field_name}"')
        self.assertContains(resp, self.prsb.name)
        self.assertContains(resp, self.other.name)
        self.assertNotContains(resp, self.inactive.name)

    def test_valid_post_creates_user_member_memberships_and_message(self):
        self.client.force_login(self.creator)
        resp = self.client.post(self.url, self._data(), follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Created Created Member.")

        user = User.objects.get(username="createdmember")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password("BlueRiver42!x"))
        self.assertEqual(user.email, "created@example.com")

        member = user.bandmember
        self.assertEqual(BandMember.objects.filter(user=user).count(), 1)
        self.assertEqual(member.tshirt_size, "L")
        self.assertEqual(member.birthday, YearlessDate(25, 12))
        memberships = BandMembership.objects.filter(member=member)
        self.assertEqual({m.band for m in memberships}, {self.prsb, self.other})

    def test_valid_post_with_zero_bands(self):
        self.client.force_login(self.creator)
        resp = self.client.post(self.url, self._data(bands=[]))
        self.assertEqual(resp.status_code, 302)
        user = User.objects.get(username="createdmember")
        self.assertEqual(BandMembership.objects.filter(member=user.bandmember).count(), 0)

    def test_invalid_posts_redisplay_with_errors_and_create_nothing(self):
        self.client.force_login(self.creator)
        cases = [
            ("duplicate username", self._data(username="creator1"), "username"),
            ("missing first name", self._data(first_name=""), "first_name"),
            ("mismatched passwords", self._data(password2="BlueRiver42!y"), "password2"),
            ("weak password", self._data(password1="123", password2="123"), "password2"),
            ("invalid phone", self._data(phone_number="not-a-phone"), "phone_number"),
        ]
        user_count_before = User.objects.count()
        for label, data, field in cases:
            with self.subTest(label=label):
                resp = self.client.post(self.url, data)
                self.assertEqual(resp.status_code, 200)
                self.assertIn(field, resp.context["form"].errors)
                self.assertEqual(User.objects.count(), user_count_before)

    def test_inactive_band_post_rejected(self):
        self.client.force_login(self.creator)
        resp = self.client.post(self.url, self._data(bands=[str(self.inactive.pk)]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("bands", resp.context["form"].errors)
        self.assertFalse(User.objects.filter(username="createdmember").exists())

    def test_home_hides_admin_when_logged_out(self):
        resp = self.client.get(reverse("band:home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Bands")
        self.assertContains(resp, "Instruments")
        self.assertNotContains(resp, reverse("band:member_create"))
        self.assertNotContains(resp, reverse("admin:index"))
        self.assertNotContains(resp, "Create New Band Member")

    def test_home_shows_admin_when_logged_in(self):
        self.client.force_login(self.creator)
        resp = self.client.get(reverse("band:home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Admin")
        self.assertContains(resp, reverse("band:member_create"))
        self.assertContains(resp, "Create New Band Member")
        self.assertContains(resp, reverse("admin:index"))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `poetry run python prsb/manage.py test band.tests.MemberCreateViewTestCase band.tests.BandRoutingTestCase.test_home_lists_the_band_and_global_links`
Expected: FAIL with `NoReverseMatch: Reverse for 'member_create' not found`

- [ ] **Step 3: Add view, URL, templates, and home sections**

In `prsb/band/views.py`, add imports. Near the top auth import line `from django.contrib.auth.mixins import LoginRequiredMixin` add:

```python
from django.contrib.auth.models import User
from django.contrib.messages.views import SuccessMessageMixin
```

And near the other local imports (`from .linking import link_member, link_song`) add:

```python
from .forms import BandMemberCreateForm
```

Add the view immediately after `ProfileUpdateView` (before the commented-out `MemberUpdateView` block):

```python
class MemberCreateView(LoginRequiredMixin, SuccessMessageMixin, generic.CreateView):
    model = User
    form_class = BandMemberCreateForm
    template_name = "band/member_create_form.html"
    success_url = reverse_lazy("band:member_create")

    def get_success_message(self, cleaned_data):
        return f"Created {self.object.get_full_name()}."
```

In `prsb/band/urls.py`, add after the `password_change_done` path and before the `instruments/` path:

```python
    path("members/create/", views.MemberCreateView.as_view(), name="member_create"),
```

Create `prsb/band/templates/band/member_create_form.html`:

```html
{% extends "band/base.html" %}

{% block title %}Create Band Member | PRSB{% endblock %}

{% block nav %}
    <a href="{% url 'band:home' %}">Home</a>
    > Create Band Member
{% endblock %}

{% block content %}
    <h1>Create Band Member</h1>

    {% if messages %}
        <ul class="messages">
            {% for message in messages %}
                <li>{{ message }}</li>
            {% endfor %}
        </ul>
    {% endif %}

    {{ form.media }}

    <form method="post">
        {% csrf_token %}

        <fieldset>
            <legend>User</legend>
            <p>{{ form.username.label_tag }}<br>{{ form.username }}{{ form.username.errors }}</p>
            <p>{{ form.password1.label_tag }}<br>{{ form.password1 }}{{ form.password1.errors }}<br>{{ form.password1.help_text }}</p>
            <p>{{ form.password2.label_tag }}<br>{{ form.password2 }}{{ form.password2.errors }}</p>
            <p>{{ form.first_name.label_tag }}<br>{{ form.first_name }}{{ form.first_name.errors }}</p>
            <p>{{ form.last_name.label_tag }}<br>{{ form.last_name }}{{ form.last_name.errors }}</p>
            <p>{{ form.email.label_tag }}<br>{{ form.email }}{{ form.email.errors }}</p>
        </fieldset>

        <fieldset>
            <legend>Band Member</legend>
            <p>{{ form.phone_number.label_tag }}<br>{{ form.phone_number }}{{ form.phone_number.errors }}</p>
            <p>{{ form.emergency_contact_name.label_tag }}<br>{{ form.emergency_contact_name }}{{ form.emergency_contact_name.errors }}</p>
            <p>{{ form.emergency_contact_phone.label_tag }}<br>{{ form.emergency_contact_phone }}{{ form.emergency_contact_phone.errors }}</p>
            <p>{{ form.bio.label_tag }}<br>{{ form.bio }}{{ form.bio.errors }}</p>
            <p>{{ form.birthday.label_tag }}<br>{{ form.birthday }}{{ form.birthday.errors }}</p>
            <p>{{ form.dietary_restrictions.label_tag }}<br>{{ form.dietary_restrictions }}{{ form.dietary_restrictions.errors }}</p>
            <p>{{ form.tshirt_size.label_tag }}<br>{{ form.tshirt_size }}{{ form.tshirt_size.errors }}</p>
        </fieldset>

        <fieldset>
            <legend>Band Membership</legend>
            {% for choice in form.bands %}
                <p>{{ choice.tag }} {{ choice.choice_label }}</p>
            {% empty %}
                <p>No active bands.</p>
            {% endfor %}
            {{ form.bands.errors }}
        </fieldset>

        <button type="submit">Create Band Member</button>
    </form>
{% endblock %}
```

Replace the whole content of `prsb/band/templates/band/home.html` with:

```html
{% extends "band/base.html" %}

{% block title %}Home | PRSB{% endblock %}

{% block nav %}
    Home
{% endblock %}

{% block content %}
    <h2>Bands</h2>
    <ul>
        {% for band in bands %}
            <li><a href="{% url 'band:band_home' band.slug %}">{{ band.name }}</a></li>
        {% endfor %}
    </ul>

    <h2>Instruments</h2>
    <p><a href="{% url 'band:instrument_list' %}">Instruments</a></p>

    {% if user.is_authenticated %}
        <h2>Admin</h2>
        <ul>
            <li><a href="{% url 'band:member_create' %}">Create New Band Member</a></li>
            <li><a href="{% url 'admin:index' %}">Django Admin</a></li>
        </ul>
    {% endif %}
{% endblock %}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `poetry run python prsb/manage.py test band.tests.MemberCreateViewTestCase band.tests.MemberCreateFormTestCase band.tests.BandRoutingTestCase`
Expected: PASS (all tests OK)

Run full test suite: `poetry run python prsb/manage.py test band`
Expected: PASS (all tests OK, including the updated routing test)

- [ ] **Step 5: Commit**

```bash
git add prsb/band/views.py prsb/band/urls.py prsb/band/templates/band/member_create_form.html prsb/band/templates/band/home.html prsb/band/tests.py
git commit -m "feat: add create band member page and home admin section"
```

---

## Self-Review

**Spec coverage:**
- Login-required create page, any logged-in user — Task 2 view + anonymous GET/POST tests.
- User fields username/password/first/last/email — Task 1 form fields, required names, Task 2 template fieldset.
- Band member fields — Task 1 `_member_field` model-generated fields; saved and asserted.
- Band membership(s) — Task 1 `bands` field + `link_member`; zero/one/many tested in Tasks 1 and 2.
- `user.is_active=True` on create — Task 1 `save()`; asserted in both test classes.
- Home page Bands / Instruments / Admin sections — Task 2 `home.html`; logged-out and logged-in tests.
- Admin visible only when logged in — `{% if user.is_authenticated %}`; existing routing test updated.
- Atomic save, validation errors create nothing — Task 1 rollback test and Task 2 invalid-post tests.
- Non-staff creation — explicit `is_staff=False` / `is_superuser=False`; asserted.

**Placeholder scan:** No unresolved placeholders; every code step contains the full code.

**Type consistency:** `BandMemberCreateForm` (Task 1) is consumed as `form_class` in Task 2 with the same field names used in both templates and tests (`birthday_0`/`birthday_1`, `bands` list of pks). URL name `member_create` is identical in urls, view `success_url`, home template, and tests.
