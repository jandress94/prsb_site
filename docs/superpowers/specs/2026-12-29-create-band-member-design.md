# Create Band Member Page Design

## Overview

Add a login-required page at `/members/create/` (`band:member_create`) that creates a user, their band member details, and their band memberships in one submission. Reorganize the home page into Bands, Instruments, and Admin sections, with Admin visible only to logged-in users.

## Access

- `LoginRequiredMixin` redirects unauthenticated requests to the login page, for both GET and POST.
- Any logged-in user can use the page. The site has no roles yet; restricting access is future work.
- The home page shows the Django Admin link to every logged-in user. Django admin still rejects non-staff users.
- Created users always have `is_staff=False` and `is_superuser=False`. The form does not expose these fields.

## Architecture

- **Form**: `BandMemberCreateForm` in new module `prsb/band/forms.py`, subclassing Django's `UserCreationForm`.
- **View**: `MemberCreateView(LoginRequiredMixin, SuccessMessageMixin, generic.CreateView)` in `prsb/band/views.py`.
- **URL**: `members/create/` named `member_create` in `prsb/band/urls.py`. It is not band-scoped because a member can join several bands.
- **Template**: `prsb/band/templates/band/member_create_form.html`.
- **Home page**: update `prsb/band/templates/band/home.html`.

## Form Fields

| Section | Field | Required |
| --- | --- | --- |
| User | Username | Yes |
| User | Password, confirm password | Yes |
| User | First name, last name | Yes |
| User | Email | No |
| Band Member | Phone number | No |
| Band Member | Emergency contact name and phone | No |
| Band Member | Bio (TinyMCE) | No |
| Band Member | Birthday | No |
| Band Member | Dietary restrictions | No |
| Band Member | T-shirt size | No |
| Band Membership | Checkbox per active band | No |

- First and last name are required because the site displays members by full name.
- Band member fields are generated from the `BandMember` model so their validation matches the profile page.
- Password checks use the configured `AUTH_PASSWORD_VALIDATORS`.
- Inactive bands are not offered, and are rejected if posted.

## Saving

All steps run in one `transaction.atomic()` block, so a failure leaves no partial records:

1. Save the user with a hashed password and `is_active=True`.
2. Update the `BandMember` row that the existing `post_save` signal creates. Do not create a second row.
3. Call the existing `link_member(band, member)` for each selected band.

On success, redirect to a blank create page with the message `Created <full name>.` On failure, redisplay the form with field errors and save nothing.

## Templates

`member_create_form.html` extends `band/base.html`:

- Breadcrumb: `Home > Create Band Member`
- Success messages above the form
- Fieldsets: User, Band Member, Band Membership
- `{{ form.media }}` to load TinyMCE for the bio field

`home.html` has three headed sections:

- **Bands**: links to each active band
- **Instruments**: link to the instrument list
- **Admin** (only when `user.is_authenticated`): Create New Band Member, Django Admin

## Testing

Add tests in `prsb/band/tests.py`:

- Anonymous GET and POST redirect to login, and POST creates no user.
- A logged-in non-staff user can open the page.
- The home page hides Admin when logged out and shows both links when logged in.
- A valid POST saves all user and band member fields, and creates exactly one `BandMember`.
- The created user is active, is not staff or superuser, and can log in with the password.
- Zero, one, and multiple selected bands create the matching active memberships.
- Missing names, duplicate username, mismatched passwords, weak password, and invalid phone number show errors and create nothing.
- Inactive bands are not offered and are rejected if posted.
- A failure while linking a band rolls back the user.
