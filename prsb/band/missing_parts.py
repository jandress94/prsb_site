from dataclasses import dataclass

from .models import Band, BandMember, PartAssignment, Song


ENGINE_ROOM_NAME = "engine room"


@dataclass(frozen=True)
class SongMissingPartsRow:
    song: Song
    pan_count: int
    engine_room_only_count: int
    missing_count: int


def _is_engine_room(name: str) -> bool:
    return name.strip().casefold() == ENGINE_ROOM_NAME


def get_missing_parts(band: Band) -> list[SongMissingPartsRow]:
    songs = list(
        Song.objects.filter(
            band_songs__band=band,
            band_songs__in_gig_rotation=True,
            band_songs__is_active=True,
        )
    )
    active_member_ids = set(
        BandMember.objects.filter(
            bandmembership__band=band,
            bandmembership__is_active=True,
            user__is_active=True,
        ).values_list("pk", flat=True)
    )
    roster_size = len(active_member_ids)

    flags = {}
    assignments = PartAssignment.objects.filter(
        song_part__song_id__in=[song.id for song in songs],
        member_id__in=active_member_ids,
    ).values_list("song_part__song_id", "member_id", "song_part__name")
    for song_id, member_id, part_name in assignments:
        has_pan, has_engine = flags.get((song_id, member_id), (False, False))
        if _is_engine_room(part_name):
            has_engine = True
        else:
            has_pan = True
        flags[(song_id, member_id)] = (has_pan, has_engine)

    rows = []
    for song in songs:
        pan = 0
        engine = 0
        for member_id in active_member_ids:
            has_pan, has_engine = flags.get((song.id, member_id), (False, False))
            if has_pan:
                pan += 1
            elif has_engine:
                engine += 1
        rows.append(SongMissingPartsRow(
            song=song,
            pan_count=pan,
            engine_room_only_count=engine,
            missing_count=roster_size - pan - engine,
        ))
    rows.sort(key=lambda row: (-row.missing_count, row.song.title.casefold()))
    return rows
