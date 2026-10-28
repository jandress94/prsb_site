# Missing Parts Report

## Goal

On each band’s reports page, add a report that, for every song in that band’s gig rotation, counts active members in three mutually exclusive buckets: pan, engine room only, and fully missing. Songs are sorted by fully missing, highest first. Song titles link to that band’s song detail page. The report shows counts only, never member names.

## Context

- Reports are band-scoped. Hub: `bands/<slug>/reports/` (`ReportsView`, `band/templates/band/reports.html`).
- Coverage Risk (`prsb/scripts/coverage_risk.py`, `CoverageRiskView`, `band/templates/band/coverage_risk.html`) already lists unassigned members per rotation song. This report does not change that page, that module, that view, or those tests.
- A song is in this band’s gig rotation when `BandSong` for this band has `in_gig_rotation=True` and `is_active=True`.
- Active members match Coverage Risk: `BandMembership` for this band with `is_active=True` and `user.is_active=True`.
- `PartAssignment` links a member to a `SongPart` and an instrument, with readiness `ready`, `backup`, or `not_ready`. It has no band. Classification uses every assignment that member has on the song. Engine Room is a `SongPart` name, not an instrument. Drum Set is the kit instrument (`is_drum_kit_cover_instrument`); this report does not read that flag.
- Song detail is `band:song_detail` at `bands/<slug>/songs/<pk>/`. `Song.get_absolute_url()` may pick another band when a song is shared. This report must link with the band whose report is open.
- `LoginRequiredMiddleware` is commented out. Coverage Risk is not login-gated. This report is not personal data, so it follows Coverage Risk, not Dietary Restrictions.

## Success criteria

- Hub lists Missing Parts with a link to this band’s report.
- One row per rotation song for this band. Another band’s rotation songs do not appear.
- Each active member is counted once per song, in exactly one bucket:
  - **Pan** — at least one assignment on this song whose part name, stripped and case-folded, is not `engine room`.
  - **Engine room only** — at least one Engine Room assignment on this song, and no pan assignment. Drum Set on Engine Room is this bucket when the member has no pan part.
  - **Fully missing** — no `PartAssignment` on this song.
- The three counts sum to the active roster size on every row.
- Any assignment counts, including `backup` and `not_ready`.
- Inactive users and inactive memberships are in none of the counts.
- Sort by fully missing descending, then song title ascending case-insensitively.
- The song title links to `band:song_detail` for this band and that song. No member names anywhere on the page.
- Empty rotation: the page says there are no songs in the gig rotation.
- Coverage Risk behavior and files stay as they are.

## Page

- URL: `bands/<slug>/reports/missing-parts/` (`band:missing_parts`)
- Template: `band/templates/band/missing_parts.html`
- Nav: Home > Reports > Missing Parts
- Title: Missing Parts
- Short note: each active member is pan (any non-Engine-Room part), engine room only (Engine Room, including Drum Set, and no pan part), or fully missing (no assignment). Highest fully-missing count first.
- Table columns: Song, Pan, Engine room only, Fully missing.
- Hub line: “Missing Parts — rotation songs ranked by how many active members have no part; also shows pan and engine-room-only counts”.

## Implementation

### Counter (`prsb/band/missing_parts.py`)

`get_missing_parts(band) -> list[SongMissingPartsRow]`

`SongMissingPartsRow` is a frozen dataclass: `song`, `pan_count`, `engine_room_only_count`, `missing_count`.

The function loads this band’s active rotation songs, this band’s active members, and those members’ assignments on those songs. It classifies each member per song using the rules above and returns rows already sorted. The view does not re-sort.

Engine Room match is `song_part.name.strip().casefold() == "engine room"`. No instrument filter.

### View, URL, hub

`MissingPartsView(BandScopedMixin, generic.TemplateView)` sets `context["report"]` from `get_missing_parts(self.band)`. No `LoginRequiredMixin`.

Add the URL next to the other report paths. Add the hub link in `reports.html`. Do not edit `coverage_risk.py`, `coverage_risk.html`, or `CoverageRiskView`.

Song links in the template use `{% url 'band:song_detail' band.slug row.song.pk %}`.

## Tests

Unit tests on `get_missing_parts`:

- Pan, engine-room-only, and fully missing are mutually exclusive and sum to the active roster.
- A member with a pan part and an Engine Room part counts as pan only.
- Drum Set on Engine Room with no pan part counts as engine room only.
- `not_ready` still counts as an assignment.
- Inactive user and inactive membership are excluded.
- A song in another band’s rotation, a song with `in_gig_rotation=False`, and an inactive `BandSong` are excluded.
- Highest fully-missing count is first. Equal counts sort by title, case-insensitive.
- Part name `engine room` matches with different case and surrounding whitespace.

View tests:

- Reports hub contains the `band:missing_parts` URL for this band.
- The report page returns 200, shows the three counts, and links the song title to this band’s song detail.
- The page does not include member names.

## Out of scope

- Changing Coverage Risk scoring, copy, unassigned-member list, template, or tests
- Listing member names
- Attendance, readiness weighting, or gig-specific staffing
- Filtering by instrument, including `is_drum_kit_cover_instrument`
- Export or print layout
