# Song List Count and Rotation Filter

## Goal

On each band’s song list, show how many songs are currently listed, and let the user limit that list to songs in the gig rotation. The count is the number of songs on screen, so it drops when the filter is on.

## Context

- Song list: `bands/<slug>/songs/` (`SongListView`, `band/templates/band/song_list.html`).
- The list is this band’s active links: `BandSong.band` is this band and `BandSong.is_active=True`, ordered by song title. `in_gig_rotation` lives on `BandSong`, not `Song`.
- Inactive links are already hidden. A song linked to another band is not in this list.
- The page has a separate POST form, “Link existing song,” whose checkbox is named `in_gig_rotation`. That checkbox sets rotation when linking. It is not this filter.
- `SongListView` does not paginate.

## Success criteria

- The heading is `Songs (N)`. `N` is the number of songs in the current list.
- A GET form above the list has a checkbox, “In gig rotation only,” and an Apply button.
- Checked Apply sends `?rotation=1`. The list is this band’s active links with `in_gig_rotation=True`. The checkbox renders checked.
- No `rotation` param, an empty value, or any value other than `1` shows every active song for this band. The checkbox renders unchecked.
- Unchecked Apply omits the checkbox, so the next page is the unfiltered list.
- `N` and the `<ul>` come from the same queryset. Inactive links and other bands’ songs are absent in both modes.
- An empty list shows `Songs (0)` and no song rows.
- Song create, the link form, and song detail stay as they are. Do not paginate the list.

## Page

- Heading: `Songs ({{ n }})`.
- Filter form: `method="get"`, no `action` (submits back to this band’s song list). Checkbox `name="rotation"` `value="1"`. Button text `Apply`.
- Place the filter after the New Song link and the link-existing form, and before the song `<ul>`.

## Implementation

### View (`SongListView`)

`rotation_only` is true only when `request.GET.get("rotation") == "1"`.

`get_queryset` keeps the current active-link filter and title order. When `rotation_only` is true, also require `band_songs__in_gig_rotation=True`.

Pass `rotation_only` in the template context. The template sets `N` from `object_list|length`. Do not add a second count query and do not set `paginate_by`.

### Tests (`band/tests.py`)

For one band, create two active songs (one in rotation, one not), one inactive link that is in rotation, and one active song on another band.

- Default GET: both active titles are present, the inactive and other-band titles are absent, the heading is `Songs (2)`, and the `rotation` checkbox is not checked.
- `?rotation=1`: only the in-rotation title is present, the heading is `Songs (1)`, and the `rotation` checkbox is checked.
- `?rotation=0` and `?rotation=`: same titles and heading `Songs (2)` as the default, and the `rotation` checkbox is not checked.
- Assert the heading as `Songs (N)</h2>` so `Songs (2)` cannot match a longer count.

## Out of scope

- A second number such as “8 of 24”
- Badges on each row
- Changing who can create, link, or edit songs
- Pagination
- Auto-submitting the checkbox without Apply
