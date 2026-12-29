from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef, Q
from django import forms
from django.db import connection, transaction
from django.forms import modelformset_factory, formset_factory, inlineformset_factory
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import generic
from tinymce.models import HTMLField

from scripts.gig_part_assignment import get_gig_part_assignments, get_max_instrument_usage, GigPartAssignment
from scripts.coverage_risk import DEFAULT_LOOKBACK, get_coverage_risk
from .missing_parts import get_missing_parts
from .upcoming_dates import upcoming_dates
from .dietary_restrictions import (
    dietary_restriction_members,
    gig_picker_rows,
    past_gigs,
    resolve_gig,
    resolve_statuses,
    status_caption_labels,
    upcoming_gigs,
)
from .forms import BandMemberCreateForm
from .linking import activate_band_song, link_member, link_song
from .models import Band, BandMembership, BandSong, Song, Gig, GigAttendance, BandMember, PartAssignment, \
    Instrument, SongPart, GigPartAssignmentOverride, GigInstrument, GigSetlistEntry, OverrideType, PerformanceReadiness
from .part_assignment_bulk import apply_bulk_part_assignments, bulk_edit_page, parse_posted_rows
from .scoping import active_bands, get_band, get_gig_for_band
from .validation import entry_pool_member_ids, validate_entry_change, validate_gig_bands


def home(request):
    return render(request, "band/home.html", {"bands": list(active_bands())})


class BandScopedMixin:
    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.band = get_band(kwargs["slug"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["band"] = self.band
        context["active_bands"] = active_bands()
        return context

    def dispatch(self, request, *args, **kwargs):
        if request.method == "POST" and not self.band.is_active and request.resolver_match.url_name in {
            "song_create",
            "gig_create",
        }:
            raise PermissionDenied("An inactive band cannot create new records.")
        request.band = self.band
        return super().dispatch(request, *args, **kwargs)

    def band_context(self, **kwargs):
        return {"band": self.band, "active_bands": active_bands(), **kwargs}


class GigBandObjectMixin:
    def get_object(self, queryset=None):
        gig = super().get_object(queryset)
        if not gig.bands.filter(pk=self.band.pk).exists():
            raise Http404
        return gig


class BandHomeView(BandScopedMixin, generic.TemplateView):
    template_name = "band/band_home.html"


class MemberListView(BandScopedMixin, generic.ListView):
    def get_queryset(self):
        return BandMember.objects.filter(
            bandmembership__band=self.band,
            bandmembership__is_active=True,
            user__is_active=True,
        ).order_by('user__first_name', 'user__last_name')


def songs_linked_to_member_bands(member):
    return Song.objects.filter(
        band_songs__is_active=True,
        band_songs__band__bandmembership__member=member,
        band_songs__band__bandmembership__is_active=True,
    ).distinct()


def members_in_song_bands(song):
    return BandMember.objects.filter(
        user__is_active=True,
        bandmembership__is_active=True,
        bandmembership__band__bandsong__song=song,
        bandmembership__band__bandsong__is_active=True,
    ).distinct()


def get_missing_songs_for_member(member: BandMember):
    assigned = PartAssignment.objects.filter(member=member, song_part__song=OuterRef("pk"))
    return songs_linked_to_member_bands(member).filter(~Exists(assigned))


class MemberDetailView(BandScopedMixin, generic.DetailView):
    model = BandMember

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        current_member = context['bandmember']

        context["part_assignments"] = PartAssignment.objects.filter(
            member=current_member,
            song_part__song__in=songs_linked_to_member_bands(current_member),
        ).order_by('song_part__song__title', 'song_part___order', 'instrument__name')

        context["missing_songs"] = get_missing_songs_for_member(current_member)

        context["upcoming_gig_attendance"] = GigAttendance.objects.filter(
            member=current_member,
            gig__start_datetime__gte=timezone.now()
        )
        return context


class ProfileDetailView(generic.DetailView):
    model = BandMember
    template_name = "band/profile_detail.html"
    context_object_name = "bandmember"

    def get_object(self, queryset=None):
        # Get the BandMember instance for the currently logged-in user
        return get_object_or_404(BandMember, user=self.request.user)


class ProfileUpdateView(generic.UpdateView):
    model = BandMember
    fields = [
        "phone_number",
        "emergency_contact_name",
        "emergency_contact_phone",
        "bio",
        "birthday",
        "dietary_restrictions",
        "tshirt_size",
    ]
    template_name = "band/profile_update.html"
    success_url = reverse_lazy("band:home")

    def get_object(self, queryset=None):
        # Get the BandMember instance for the currently logged-in user
        return get_object_or_404(BandMember, user=self.request.user)



class MemberCreateView(LoginRequiredMixin, SuccessMessageMixin, generic.CreateView):
    model = User
    form_class = BandMemberCreateForm
    template_name = "band/member_create_form.html"
    success_url = reverse_lazy("band:member_create")

    def get_success_message(self, cleaned_data):
        return f"Created {self.object.get_full_name()}."


# class MemberUpdateView(generic.UpdateView):
#     model = BandMember
#     template_name_suffix = '_update_form'
#     fields = [#'user__email',
#               'phone_number',
#               'emergency_contact_name',
#               'emergency_contact_phone']


class SongListView(BandScopedMixin, generic.ListView):
    model = Song

    def rotation_only(self):
        return self.request.GET.get("rotation") == "1"

    def get_queryset(self):
        conditions = {
            "band_songs__band": self.band,
            "band_songs__is_active": True,
        }
        if self.rotation_only():
            conditions["band_songs__in_gig_rotation"] = True
        return Song.objects.filter(**conditions).order_by("title")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["rotation_only"] = self.rotation_only()
        return context


class SongDetailView(BandScopedMixin, generic.DetailView):
    model = Song

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        song = context['song']

        context["band_song"] = BandSong.objects.filter(band=self.band, song=song).first()
        context["other_bands"] = Band.objects.filter(
            bandsong__song=song,
            bandsong__is_active=True,
        ).exclude(pk=self.band.pk)

        active_members = BandMember.objects.filter(
            bandmembership__band=self.band,
            bandmembership__is_active=True,
            user__is_active=True,
        ).order_by('user__first_name', 'user__last_name')
        context["part_assignments"] = part_assignments = PartAssignment.objects.filter(
            song_part__song=song,
            member__in=active_members,
        ).order_by('song_part___order', 'instrument__name', 'member__user__first_name', 'member__user__last_name')

        all_parts = SongPart.objects.filter(song=song)
        context['missing_parts'] = [p for p in all_parts if p not in {pa.song_part for pa in part_assignments}]

        assigned_member_ids = {pa.member_id for pa in part_assignments}
        context['missing_members'] = [m for m in active_members if m.pk not in assigned_member_ids]

        return context


SongPartSoloFormSet = inlineformset_factory(
    Song,
    SongPart,
    fields=("has_solo",),
    extra=0,
    can_delete=False,
)


class SongRotationFormMixin:
    def save_band_song_rotation(self, band, song, in_gig_rotation):
        band_song = BandSong.objects.filter(band=band, song=song).first()
        if band_song is None:
            link_song(band, song, in_gig_rotation=in_gig_rotation)
        else:
            band_song.in_gig_rotation = in_gig_rotation
            band_song.save(update_fields=["in_gig_rotation"])


class SongCreateForm(SongRotationFormMixin, forms.ModelForm):
    in_gig_rotation = forms.BooleanField(required=False, label="In gig rotation")

    class Meta:
        model = Song
        fields = ['title', 'composer', 'duration', 'form']


class SongUpdateForm(SongRotationFormMixin, forms.ModelForm):
    in_gig_rotation = forms.BooleanField(required=False, label="In gig rotation")

    class Meta:
        model = Song
        fields = ['title', 'composer', 'duration', 'form']


class SongUpdateView(BandScopedMixin, generic.UpdateView):
    model = Song
    template_name_suffix = '_update_form'
    form_class = SongUpdateForm

    def get_initial(self):
        initial = super().get_initial()
        band_song = BandSong.objects.filter(band=self.band, song=self.object).first()
        if band_song is not None:
            initial["in_gig_rotation"] = band_song.in_gig_rotation
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.request.POST:
            context["parts_formset"] = SongPartSoloFormSet(
                self.request.POST,
                instance=self.object,
                prefix="parts",
            )
        else:
            context["parts_formset"] = SongPartSoloFormSet(
                instance=self.object,
                prefix="parts",
            )
        return context

    def form_valid(self, form):
        context = self.get_context_data()
        formset = context["parts_formset"]
        if formset.is_valid():
            self.object = form.save()
            formset.instance = self.object
            formset.save()
            form.save_band_song_rotation(
                self.band,
                self.object,
                form.cleaned_data.get("in_gig_rotation", False),
            )
            return redirect(self.get_success_url())
        return self.render_to_response(self.get_context_data(form=form))

    def get_success_url(self):
        return reverse("band:song_detail", kwargs={"slug": self.band.slug, "pk": self.object.pk})


class SongCreateView(BandScopedMixin, generic.CreateView):
    model = Song
    template_name_suffix = '_create_form'
    form_class = SongCreateForm

    def form_valid(self, form):
        self.object = form.save()
        link_song(
            self.band,
            self.object,
            in_gig_rotation=form.cleaned_data.get("in_gig_rotation", False),
        )
        return redirect(self.get_success_url())

    def get_success_url(self):
        return reverse("band:song_detail", kwargs={"slug": self.band.slug, "pk": self.object.pk})


class BandMembershipManageView(LoginRequiredMixin, generic.TemplateView):
    template_name = "band/manage_memberships.html"

    def _active_bands_and_members(self):
        bands = list(active_bands())
        members = list(
            BandMember.objects.filter(user__is_active=True)
            .select_related("user")
            .order_by("user__first_name", "user__last_name")
        )
        return bands, members

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        bands, members = self._active_bands_and_members()
        active_pairs = set(
            BandMembership.objects.filter(
                band__in=bands,
                member__in=members,
                is_active=True,
            ).values_list("member_id", "band_id")
        )
        context["bands"] = bands
        context["rows"] = [
            {
                "member": member,
                "cells": [
                    {"band": band, "is_active": (member.pk, band.pk) in active_pairs}
                    for band in bands
                ],
            }
            for member in members
        ]
        return context

    def post(self, request, *args, **kwargs):
        bands, members = self._active_bands_and_members()
        band_by_id = {band.pk: band for band in bands}
        member_by_id = {member.pk: member for member in members}

        selected_pairs = set()
        for raw in request.POST.getlist("memberships"):
            try:
                member_id_str, band_id_str = raw.split(":", 1)
                pair = (int(member_id_str), int(band_id_str))
            except ValueError:
                continue
            if pair[0] in member_by_id and pair[1] in band_by_id:
                selected_pairs.add(pair)

        with transaction.atomic():
            for member_id, band_id in selected_pairs:
                link_member(band_by_id[band_id], member_by_id[member_id])
            for membership in BandMembership.objects.filter(
                band__in=bands,
                member__in=members,
                is_active=True,
            ):
                if (membership.member_id, membership.band_id) not in selected_pairs:
                    membership.is_active = False
                    membership.save(update_fields=["is_active"])

        messages.success(request, "Band memberships updated.")
        return redirect("band:manage_memberships")


class BandSongManageView(LoginRequiredMixin, generic.TemplateView):
    template_name = "band/manage_band_songs.html"

    def _active_bands_and_songs(self):
        bands = list(active_bands())
        songs = list(Song.objects.order_by("title"))
        return bands, songs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        bands, songs = self._active_bands_and_songs()
        active_pairs = set(
            BandSong.objects.filter(
                band__in=bands,
                song__in=songs,
                is_active=True,
            ).values_list("song_id", "band_id")
        )
        context["bands"] = bands
        context["rows"] = [
            {
                "song": song,
                "cells": [
                    {"band": band, "is_active": (song.pk, band.pk) in active_pairs}
                    for band in bands
                ],
            }
            for song in songs
        ]
        return context

    def post(self, request, *args, **kwargs):
        bands, songs = self._active_bands_and_songs()
        band_by_id = {band.pk: band for band in bands}
        song_by_id = {song.pk: song for song in songs}

        selected_pairs = set()
        for raw in request.POST.getlist("band_songs"):
            try:
                song_id_str, band_id_str = raw.split(":", 1)
                pair = (int(song_id_str), int(band_id_str))
            except ValueError:
                continue
            if pair[0] in song_by_id and pair[1] in band_by_id:
                selected_pairs.add(pair)

        with transaction.atomic():
            for song_id, band_id in selected_pairs:
                activate_band_song(band_by_id[band_id], song_by_id[song_id])
            for band_song in BandSong.objects.filter(
                band__in=bands,
                song__in=songs,
                is_active=True,
            ):
                if (band_song.song_id, band_song.band_id) not in selected_pairs:
                    band_song.is_active = False
                    band_song.save(update_fields=["is_active"])

        messages.success(request, "Band songs updated.")
        return redirect("band:manage_band_songs")


class PartAssignmentForm(forms.ModelForm):
    class Meta:
        model = PartAssignment
        fields = ['member', 'song_part', 'instrument', 'performance_readiness', 'can_solo']

    def __init__(self, *args, **kwargs):
        member_id = kwargs.pop('member_id', None)
        song_id = kwargs.pop('song_id', None)
        super().__init__(*args, **kwargs)

        if member_id is not None:
            member = BandMember.objects.get(pk=member_id)
            self.fields['member'].initial = member
            self.fields['member'].queryset = BandMember.objects.filter(pk=member_id)
            self.fields['member'].disabled = True

            self.member_id = member_id
            self.member_name = member.user.get_full_name()
        else:
            member = None
            self.fields['member'].queryset = BandMember.objects.filter(user__is_active=True)

        if song_id is not None:
            song = Song.objects.get(pk=song_id)
            self.fields['song_part'].queryset = SongPart.objects.filter(song_id=song_id).order_by('song', '_order')
            self.song_id = song_id
            self.song_name = song.title
            if member is None:
                self.fields['member'].queryset = members_in_song_bands(song)
        elif member is not None:
            self.fields['song_part'].queryset = SongPart.objects.filter(
                song__in=songs_linked_to_member_bands(member),
            ).order_by('song', '_order')
        else:
            self.fields['song_part'].queryset = SongPart.objects.order_by('song', '_order')

        self.fields['song_part'].queryset = self.fields['song_part'].queryset.select_related('song')
        self.solo_part_ids = list(
            self.fields['song_part'].queryset.filter(has_solo=True).values_list('pk', flat=True)
        )

    def clean(self):
        cleaned_data = super().clean()
        song_part = cleaned_data.get('song_part')
        can_solo = cleaned_data.get('can_solo')
        if can_solo and song_part is not None and not song_part.has_solo:
            self.add_error('can_solo', 'Can only solo on a part that has a solo.')
        if song_part is not None and not song_part.has_solo:
            cleaned_data['can_solo'] = False
        return cleaned_data


class MemberPartAssignmentCreateView(BandScopedMixin, generic.CreateView):
    model = PartAssignment
    form_class = PartAssignmentForm
    template_name_suffix = '_create_form'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['member_id'] = self.kwargs['member_id']
        return kwargs

    def get_success_url(self):
        return reverse(
            "band:member_detail",
            kwargs={"slug": self.band.slug, "pk": self.kwargs["member_id"]},
        )


class MemberPartAssignmentUpdateView(BandScopedMixin, generic.UpdateView):
    model = PartAssignment
    form_class = PartAssignmentForm
    template_name_suffix = '_update_form'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['member_id'] = self.kwargs['member_id']
        return kwargs

    def get_success_url(self):
        return reverse(
            "band:member_detail",
            kwargs={"slug": self.band.slug, "pk": self.kwargs["member_id"]},
        )


class SongPartAssignmentCreateView(BandScopedMixin, generic.CreateView):
    model = PartAssignment
    form_class = PartAssignmentForm
    template_name_suffix = '_create_form'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['song_id'] = self.kwargs['song_id']
        return kwargs

    def get_success_url(self):
        return reverse(
            "band:song_detail",
            kwargs={"slug": self.band.slug, "pk": self.kwargs["song_id"]},
        )


class SongPartAssignmentUpdateView(BandScopedMixin, generic.UpdateView):
    model = PartAssignment
    form_class = PartAssignmentForm
    template_name_suffix = '_update_form'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['song_id'] = self.kwargs['song_id']
        return kwargs

    def get_success_url(self):
        return reverse(
            "band:song_detail",
            kwargs={"slug": self.band.slug, "pk": self.kwargs["song_id"]},
        )


class SongPartAssignmentBulkEditView(BandScopedMixin, generic.View):
    template_name = "band/partassignment_bulk_edit.html"

    def _song(self):
        return get_object_or_404(Song, pk=self.kwargs["song_id"])

    def _context(self, song, errors, rows):
        return self.band_context(
            song=song,
            errors=errors or [],
            **bulk_edit_page(song, self.band, rows),
        )

    def get(self, request, slug, song_id):
        song = self._song()
        return render(request, self.template_name, self._context(song, errors=None, rows=None))

    def post(self, request, slug, song_id):
        song = self._song()
        rows = parse_posted_rows(request.POST)
        errors = apply_bulk_part_assignments(song, self.band, rows)
        if errors:
            return render(request, self.template_name, self._context(song, errors=errors, rows=rows))
        return redirect("band:song_detail", slug=self.band.slug, pk=song.pk)


class GigListView(BandScopedMixin, generic.ListView):
    model = Gig

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['upcoming_gigs'] = Gig.objects.filter(
            bands=self.band,
            end_datetime__gte=timezone.now(),
        ).order_by('start_datetime')
        past_qs = Gig.objects.filter(
            bands=self.band,
            end_datetime__lt=timezone.now(),
        ).order_by('-start_datetime', '-pk')
        paginator = Paginator(past_qs, 10)
        page_obj = paginator.get_page(self.request.GET.get('page'))
        context['paginator'] = paginator
        context['page_obj'] = page_obj
        context['is_paginated'] = page_obj.has_other_pages()
        context['past_gigs'] = page_obj.object_list
        return context


class GigForm(forms.ModelForm):
    bands = forms.ModelMultipleChoiceField(queryset=Band.objects.none())

    class Meta:
        model = Gig
        fields = ['name',
                  'bands',
                  'start_datetime',
                  'end_datetime',
                  'address',
                  'notes',
                  'include_in_stats']

    # Override the widget for the DateTimeField
    start_datetime = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'})
    )
    end_datetime = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'})
    )
    notes = HTMLField()

    def __init__(self, *args, band=None, **kwargs):
        self.band = band
        super().__init__(*args, **kwargs)
        current_ids = []
        if self.instance.pk:
            current_ids = list(self.instance.bands.values_list("pk", flat=True))
        elif band is not None:
            current_ids = [band.pk]
            self.fields["bands"].initial = [band.pk]
        self.fields["bands"].queryset = Band.objects.filter(
            Q(is_active=True) | Q(pk__in=current_ids),
        ).distinct()

    def clean_bands(self):
        bands = self.cleaned_data["bands"]
        entries = []
        if self.instance.pk:
            entries = list(GigSetlistEntry.objects.filter(gig=self.instance))
        validate_gig_bands(self.instance, bands, entries)
        return bands


class GigInstrumentForm(forms.ModelForm):
    class Meta:
        model = GigInstrument
        fields = ['instrument', 'gig_quantity']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['instrument'].disabled = True

GigInstrumentFormSet = inlineformset_factory(
    Gig,
    GigInstrument,  # Related model
    form=GigInstrumentForm,
    extra=0
)


class GigCreateView(BandScopedMixin, generic.CreateView):
    model = Gig
    form_class = GigForm
    template_name_suffix = '_update_form'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["band"] = self.band
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['is_create'] = True

        if self.request.POST:
            context['instrument_formset'] = GigInstrumentFormSet(self.request.POST)
        else:
            context['instrument_formset'] = GigInstrumentFormSet()
        return context

    def form_valid(self, form):
        context = self.get_context_data()
        instrument_formset = context['instrument_formset']

        if form.is_valid() and instrument_formset.is_valid():
            self.object = form.save()
            instrument_formset.instance = self.object  # Link the formset to this Gig
            instrument_formset.save()  # Save the related GigInstrument instances
            if form.cleaned_data["bands"].count() == 1:
                GigSetlistEntry.objects.filter(gig=self.object, song__isnull=False).update(
                    staffing_mode="",
                    staffing_band=None,
                )
            return redirect(self.get_success_url())

        return self.form_invalid(form)

    def get_success_url(self):
        return reverse("band:gig_detail", kwargs={"slug": self.band.slug, "pk": self.object.pk})


def _gig_attendance_eligible_member_ids(gig):
    return set(
        BandMembership.objects.filter(
            band__in=gig.bands.all(),
            is_active=True,
            member__user__is_active=True,
        ).values_list("member_id", flat=True)
    )


def _gig_missing_attendance_members(gig):
    return BandMember.objects.filter(
        bandmembership__band__in=gig.bands.all(),
        bandmembership__is_active=True,
        user__is_active=True,
    ).exclude(
        pk__in=GigAttendance.objects.filter(gig=gig).values_list("member_id", flat=True),
    ).distinct().select_related("user").order_by("user__first_name", "user__last_name")


def _gig_member_band_labels(gig):
    # Attendance is one row per member, so two gig bands share one combined heading.
    memberships = (
        BandMembership.objects.filter(band__in=gig.bands.all())
        .order_by("band__name")
        .values_list("member_id", "band__name", "is_active")
    )
    active = {}
    inactive = {}
    for member_id, band_name, is_active in memberships:
        names = (active if is_active else inactive).setdefault(member_id, [])
        if band_name not in names:
            names.append(band_name)
    labels = {}
    for member_id in set(active) | set(inactive):
        labels[member_id] = ", ".join(active.get(member_id) or inactive.get(member_id, []))
    return labels


def _availability_groups(items, labels, multi_band):
    labeled = []
    for item in items:
        member = item if isinstance(item, BandMember) else item.member
        label = labels.get(member.pk, "") if multi_band else ""
        labeled.append((label, member.user.get_full_name(), member))
    labeled.sort(key=lambda row: (row[0], row[1]))

    groups = []
    for label, _name, member in labeled:
        if not groups or groups[-1]["label"] != label:
            groups.append({"label": label, "members": []})
        groups[-1]["members"].append(member)
    return groups


def _form_member_id(form):
    raw = form["member_id"].value()
    if raw in (None, ""):
        return None
    return int(raw)


def _form_groups(formset, labels, multi_band):
    unnamed = []
    for form in formset:
        if getattr(form, "member_name", None):
            continue
        member_id = _form_member_id(form)
        if member_id is None:
            form.member_name = ""
            continue
        unnamed.append((form, member_id))
    if unnamed:
        names = {
            member.pk: member.user.get_full_name()
            for member in BandMember.objects.filter(
                pk__in=[member_id for _form, member_id in unnamed],
            ).select_related("user")
        }
        for form, member_id in unnamed:
            form.member_name = names.get(member_id, "")

    rows = []
    for form in formset:
        member_id = _form_member_id(form)
        label = labels.get(member_id, "") if multi_band else ""
        rows.append((label, form.member_name, form))
    rows.sort(key=lambda row: (row[0], row[1]))

    groups = []
    for label, _name, form in rows:
        if not groups or groups[-1]["label"] != label:
            groups.append({"label": label, "forms": []})
        groups[-1]["forms"].append(form)
    return groups


class GigDetailView(BandScopedMixin, GigBandObjectMixin, generic.DetailView):
    model = Gig

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        gig = context['object']

        context['setlist'] = set_list = GigSetlistEntry.objects.filter(gig=gig).select_related("song", "staffing_band")

        if len(set_list) > 0:
            music_duration = timedelta()
            total_duration = timedelta()

            for set_list_entry in set_list:
                if set_list_entry.song is None:
                    total_duration += set_list_entry.break_duration
                elif set_list_entry.song.duration is not None:
                    music_duration += set_list_entry.song.duration

            context['music_duration'] = music_duration
            total_duration += music_duration
            if total_duration != music_duration:
                context['total_duration'] = total_duration

        labels = _gig_member_band_labels(gig)
        multi_band = gig.bands.count() >= 2
        context["show_band_groups"] = multi_band
        for availability in GigAttendance.AVAILABILITY_CHOICES:
            members = gig.gigattendance_set.filter(status=availability).select_related("member__user")
            context[f"{availability}_members"] = sorted(members, key=lambda ga: ga.member.user.get_full_name())
            context[f"{availability}_groups"] = _availability_groups(members, labels, multi_band)

        context["missing_members"] = missing = _gig_missing_attendance_members(gig)
        context["missing_groups"] = _availability_groups(missing, labels, multi_band)

        return context


class GigUpdateView(BandScopedMixin, GigBandObjectMixin, generic.UpdateView):
    model = Gig
    form_class = GigForm
    template_name_suffix = '_update_form'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["band"] = self.band
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['is_create'] = False

        if self.request.POST:
            context['instrument_formset'] = GigInstrumentFormSet(self.request.POST, instance=self.object)
        else:
            context['instrument_formset'] = GigInstrumentFormSet(instance=self.object)
        return context

    def form_valid(self, form):
        context = self.get_context_data()
        instrument_formset = context['instrument_formset']

        if form.is_valid() and instrument_formset.is_valid():
            self.object = form.save()  # Save the Gig instance
            instrument_formset.instance = self.object  # Link the formset to this Gig
            GigInstrument.objects.filter(gig=self.object).exclude(id__in={form.instance.id for form in instrument_formset.forms}).delete()
            instrument_formset.save()  # Save the related GigInstrument instances
            if form.cleaned_data["bands"].count() == 1:
                GigSetlistEntry.objects.filter(gig=self.object, song__isnull=False).update(
                    staffing_mode="",
                    staffing_band=None,
                )
            return redirect(self.get_success_url())

        return self.form_invalid(form)

    def get_success_url(self):
        return reverse("band:gig_detail", kwargs={"slug": self.band.slug, "pk": self.object.pk})


class GigAvailabilityForm(forms.Form):
    attendance_id = forms.IntegerField(widget=forms.HiddenInput(), required=False)
    member_id = forms.IntegerField(widget=forms.HiddenInput())
    status = forms.ChoiceField(choices=[(None, '------')] + list(GigAttendance.AVAILABILITY_CHOICES.items()), required=False)

    def __init__(self, *args, **kwargs):
        self.eligible_member_ids = kwargs.pop("eligible_member_ids", None)
        super().__init__(*args, **kwargs)

        if 'initial' not in kwargs:
            return

        member = kwargs['initial']['member']

        self.fields['member_id'].initial = member.user_id
        self.member_name = member.user.get_full_name()

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("attendance_id") is None and cleaned_data.get("status"):
            member_id = cleaned_data.get("member_id")
            if self.eligible_member_ids is not None and member_id not in self.eligible_member_ids:
                raise ValidationError("That member is not on an active gig band roster.")
        return cleaned_data

GigAvailabilityFormSet = formset_factory(GigAvailabilityForm, extra=0)


class GigAvailabilityUpdateView(BandScopedMixin, generic.View):
    template_name = 'band/gig_availability_update.html'

    def get(self, request, gig_id, slug):
        gig = get_gig_for_band(gig_id, self.band)

        existing_gig_attendance = GigAttendance.objects.filter(gig=gig).select_related("member__user")
        initial_data = [
            {
                'attendance_id': ga.id,
                'member': ga.member,
                'status': ga.status
            }
            for ga in existing_gig_attendance
        ]

        missing_members = _gig_missing_attendance_members(gig)
        initial_data += [
            {
                'attendance_id': None,
                'member': member,
                'status': None
            }
            for member in missing_members
        ]

        initial_data = sorted(initial_data, key=lambda x: x['member'].user.get_full_name())

        eligible_member_ids = _gig_attendance_eligible_member_ids(gig)
        formset = GigAvailabilityFormSet(
            initial=initial_data,
            form_kwargs={"eligible_member_ids": eligible_member_ids},
        )
        return self._render_availability(request, gig, formset)

    def post(self, request, gig_id, slug):
        gig = get_gig_for_band(gig_id, self.band)
        eligible_member_ids = _gig_attendance_eligible_member_ids(gig)
        formset = GigAvailabilityFormSet(
            request.POST,
            form_kwargs={"eligible_member_ids": eligible_member_ids},
        )

        if formset.is_valid():
            new_gig_attendance = []
            modified_gig_attendance = []
            deleted_gig_attendance = []
            for form in formset:
                if form.cleaned_data['attendance_id'] is not None:
                    if form.cleaned_data['status'] == '':
                        deleted_gig_attendance.append(form)
                    else:   # TODO: only things that have actually changed
                        modified_gig_attendance.append(form)
                elif form.cleaned_data['status'] != '':
                    new_gig_attendance.append(form)

            GigAttendance.objects.bulk_create([GigAttendance(gig=gig, member_id=form.cleaned_data['member_id'], status=form.cleaned_data['status']) for form in new_gig_attendance])
            GigAttendance.objects.bulk_update([GigAttendance(id=form.cleaned_data['attendance_id'], status=form.cleaned_data['status']) for form in modified_gig_attendance], ['status'])
            GigAttendance.objects.filter(id__in=[form.cleaned_data['attendance_id'] for form in deleted_gig_attendance]).delete()

            return redirect("band:gig_detail", slug=self.band.slug, pk=gig.id)
        else:
            return self._render_availability(request, gig, formset)

    def _render_availability(self, request, gig, formset):
        multi_band = gig.bands.count() >= 2
        return render(request, self.template_name, self.band_context(
            gig=gig,
            formset=formset,
            form_groups=_form_groups(formset, _gig_member_band_labels(gig), multi_band),
            show_band_groups=multi_band,
        ))


class GigSetlistEntryForm(forms.ModelForm):
    staffing_mode = forms.ChoiceField(
        choices=[
            ("", "---------"),
            ("only", "Only this band"),
            ("prefer", "Prefer this band"),
            ("any", "Any band on the gig"),
        ],
        required=False,
    )

    class Meta:
        model = GigSetlistEntry
        fields = ['song', 'break_duration', 'staffing_mode', 'staffing_band']

    def __init__(self, *args, gig=None, **kwargs):
        self.gig = gig
        super().__init__(*args, **kwargs)
        if gig is not None:
            song_filter = Q(
                band_songs__band__in=gig.bands.all(),
                band_songs__is_active=True,
            )
            if self.instance.song_id:
                song_filter |= Q(pk=self.instance.song_id)
            self.fields["song"].queryset = Song.objects.filter(song_filter).distinct()
            self.fields["staffing_band"].queryset = gig.bands.all()
            self.show_staffing_fields = gig.bands.count() >= 2
        else:
            self.show_staffing_fields = False

    def clean(self):
        cleaned_data = super().clean()
        if self.gig is None:
            return cleaned_data
        if self.gig.bands.count() < 2:
            cleaned_data["staffing_mode"] = ""
            cleaned_data["staffing_band"] = None
            return cleaned_data
        previous = self.instance if self.instance.pk else None
        entry = GigSetlistEntry(
            gig=self.gig,
            song=cleaned_data.get("song"),
            staffing_mode=cleaned_data.get("staffing_mode") or "",
            staffing_band=cleaned_data.get("staffing_band"),
        )
        validate_entry_change(entry, previous=previous, gig_bands=set(self.gig.bands.all()))
        return cleaned_data


def gig_setlist_entry_formset(gig):
    class GigSetlistEntryFormForGig(GigSetlistEntryForm):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, gig=gig, **kwargs)

    return modelformset_factory(
        GigSetlistEntry,
        form=GigSetlistEntryFormForGig,
        extra=0,
        can_delete=True,
        can_delete_extra=True,
    )


class GigSetlistUpdateView(BandScopedMixin, generic.View):
    template_name = 'band/gig_setlist_update.html'

    def get(self, request, gig_id, slug):
        gig = get_gig_for_band(gig_id, self.band)
        formset = gig_setlist_entry_formset(gig)(queryset=GigSetlistEntry.objects.filter(gig=gig))
        return render(
            request,
            self.template_name,
            self.band_context(formset=formset, gig=gig, show_staffing_fields=gig.bands.count() >= 2),
        )

    def post(self, request, gig_id, slug):
        gig = get_gig_for_band(gig_id, self.band)
        formset = gig_setlist_entry_formset(gig)(request.POST)
        formset.clean()

        for i in range(len(formset.forms) - 1, -1, -1):
            if not formset.forms[i].cleaned_data:
                formset.forms.pop(i)

        if formset.is_valid():
            formset.save(commit=False)
            GigSetlistEntry.objects.filter(gig=gig).exclude(id__in={form.instance.id for form in formset.forms}).delete()

            for i, form in enumerate(formset.forms):
                form.instance.gig = gig  # Ensure each entry is linked to the correct gig
                form.instance._order = i
                if gig.bands.count() < 2:
                    form.instance.staffing_mode = ""
                    form.instance.staffing_band = None
                form.instance.save()

            return redirect("band:gig_detail", slug=self.band.slug, pk=gig.id)

        return render(
            request,
            self.template_name,
            self.band_context(
                formset=formset,
                gig=gig,
                show_staffing_fields=gig.bands.count() >= 2,
            ),
        )


class GigSetlistAddSongView(BandScopedMixin, generic.View):
    def post(self, request, *args, **kwargs):
        gig_id = kwargs["gig_id"]
        gig = get_gig_for_band(gig_id, self.band)
        if gig.bands.count() >= 2:
            return HttpResponseRedirect(
                reverse(
                    "band:gig_setlist_update",
                    kwargs={"slug": self.band.slug, "gig_id": gig_id},
                )
            )

        setlist_entry = GigSetlistEntry(gig_id=gig_id, song_id=kwargs["song_id"])
        setlist_entry.save()

        return HttpResponseRedirect(
            reverse(
                "band:gig_part_assignments_detail",
                kwargs={"slug": self.band.slug, "pk": gig_id},
            )
        )


class GigPartAssignmentsDetailView(BandScopedMixin, generic.TemplateView):
    template_name = 'band/gig_part_assignments.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        gig_id = context['pk']

        context["gig"] = gig = get_gig_for_band(gig_id, self.band)

        context['part_assignment_overrides'] = GigPartAssignmentOverride.objects.filter(gig_instrument__gig=gig).order_by('song_part__song', 'song_part', 'member')

        context["gig_part_assignments_setlist"], context["gig_part_assignments_recs"], member_song_counts = get_gig_part_assignments(gig, context['part_assignment_overrides'])
        context['member_song_counts'] = sorted([(k, v) for k, v in member_song_counts.items()], key=lambda x: x[1], reverse=True)

        scoped_assignments = (
            context["gig_part_assignments_setlist"]
            if context["gig_part_assignments_setlist"]
            else context["gig_part_assignments_recs"]
        )
        gig_instruments = list(GigInstrument.objects.filter(gig=gig).select_related("instrument"))
        context["max_instrument_usage"] = get_max_instrument_usage(scoped_assignments, gig_instruments)

        return context


class GigInstrumentChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj: GigInstrument):
        return obj.instrument


class GigPartAssignmentOverrideForm(forms.ModelForm):
    class Meta:
        model = GigPartAssignmentOverride
        fields = ['override_type', 'member', 'song_part', 'gig_instrument', 'performance_readiness']

    gig_instrument = GigInstrumentChoiceField(
        queryset=GigInstrument.objects.all(),   # will be overridden below when we know which gig
        label='Instrument'
    )

    def __init__(self, *args, **kwargs):
        self.gig_id = kwargs.pop('gig_id')
        self.gig_name = kwargs.pop('gig_name')
        super().__init__(*args, **kwargs)

        self.fields['member'].queryset = BandMember.objects.filter(Exists(GigAttendance.objects.filter(member=OuterRef("pk"),
                                                                                                       gig_id=self.gig_id,
                                                                                                       status=GigAttendance.AVAILABLE)),
                                                                   user__is_active=True)
        gig_band_ids = Gig.objects.filter(pk=self.gig_id).values_list("bands", flat=True)
        self.fields['song_part'].queryset = SongPart.objects.filter(
            song__band_songs__band__in=gig_band_ids,
            song__band_songs__in_gig_rotation=True,
            song__band_songs__is_active=True,
        ).distinct().order_by('song', '_order')
        self.fields['gig_instrument'].queryset = GigInstrument.objects.filter(gig_id=self.gig_id)
        self.fields['performance_readiness'].required = False

    def clean(self):
        cleaned_data = super().clean()
        override_type = cleaned_data.get('override_type')
        if override_type == OverrideType.NOT_PLAYING:
            cleaned_data['performance_readiness'] = PerformanceReadiness.READY
        elif override_type == OverrideType.ASSIGN and not cleaned_data.get('performance_readiness'):
            self.add_error('performance_readiness', 'This field is required.')
        member = cleaned_data.get("member")
        song_part = cleaned_data.get("song_part")
        if member and song_part:
            entries = GigSetlistEntry.objects.filter(
                gig_id=self.gig_id, song_id=song_part.song_id,
            )
            if any(member.pk not in entry_pool_member_ids(entry) for entry in entries):
                self.add_error("member", "That member is outside the staffing pool for this song.")
        return cleaned_data


class GigPartAssignmentOverrideCreateView(BandScopedMixin, generic.CreateView):
    model = GigPartAssignmentOverride
    form_class = GigPartAssignmentOverrideForm
    template_name_suffix = '_create_form'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        gig = get_gig_for_band(self.kwargs["pk"], self.band)
        kwargs["gig_id"] = gig.id
        kwargs["gig_name"] = gig.name
        return kwargs

    def get_success_url(self):
        return reverse(
            "band:gig_part_assignments_detail",
            kwargs={"slug": self.band.slug, "pk": self.kwargs["pk"]},
        )


class GigPartAssignmentOverrideDeleteView(BandScopedMixin, generic.View):
    def post(self, request, pk, override_id, slug):
        get_gig_for_band(pk, self.band)
        override = get_object_or_404(
            GigPartAssignmentOverride,
            pk=override_id,
            gig_instrument__gig_id=pk,
        )
        override.delete()
        return HttpResponseRedirect(
            reverse(
                "band:gig_part_assignments_detail",
                kwargs={"slug": self.band.slug, "pk": pk},
            )
        )


class GigPartAssignmentPrintView(BandScopedMixin, generic.TemplateView):
    template_name = 'band/gig_part_assignment_print.html'

    @staticmethod
    def _sort_by_setlist_order(_gig: Gig, assignments: list[GigPartAssignment]) -> list[GigPartAssignment]:
        return sorted(
            assignments,
            key=lambda assignment: (
                assignment.setlist_entry._order if assignment.setlist_entry is not None else 0
            ),
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        gig_id = context['pk']

        context["gig"] = gig = get_gig_for_band(gig_id, self.band)

        overrides = GigPartAssignmentOverride.objects.filter(
            gig_instrument__gig=gig).order_by('song_part__song', 'song_part', 'member')

        assignments, _, _ = get_gig_part_assignments(gig, overrides)

        ordering_method = self.request.GET.get('order', 'alphabetic')
        if ordering_method == 'setlist':
            context["gig_part_assignments_setlist"] = self._sort_by_setlist_order(gig, assignments)
        else:
            context["gig_part_assignments_setlist"] = assignments

        return context


class GigPartAssignmentByMemberView(BandScopedMixin, generic.TemplateView):
    """Part assignments grouped by band member; each member's table has one row per song they play."""
    template_name = 'band/gig_part_assignment_by_member.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        gig_id = context['pk']
        context["gig"] = gig = get_gig_for_band(gig_id, self.band)

        overrides = GigPartAssignmentOverride.objects.filter(
            gig_instrument__gig=gig
        ).order_by('song_part__song', 'song_part', 'member')

        setlist_assignments, _, _ = get_gig_part_assignments(gig, list(overrides))
        setlist_sorted = GigPartAssignmentPrintView._sort_by_setlist_order(gig, setlist_assignments)

        # 1-based song number from this entry's setlist position, so a repeated song
        # keeps the later entry's number instead of the first entry's.
        member_rows = {}
        for gpa in setlist_sorted:
            song_number = gpa.setlist_entry._order + 1 if gpa.setlist_entry is not None else 0
            for pa in gpa.part_assignments:
                row = (
                    song_number,
                    gpa.song.title,
                    pa.song_part,
                    pa.instrument,
                    getattr(pa, "is_drum_kit_cover", False),
                )
                member_rows.setdefault(pa.member, []).append(row)

        for rows in member_rows.values():
            rows.sort(key=lambda r: r[0])

        # Sort members by name for stable display order
        members_sorted = sorted(member_rows.keys(), key=lambda m: (m.user.first_name, m.user.last_name))
        context['member_assignments'] = [(member, member_rows[member]) for member in members_sorted]

        return context


class InstrumentListView(generic.ListView):
    model = Instrument


MAX_LOOKBACK = 200


def _parse_lookback(request) -> int:
    raw = request.GET.get("n")
    if raw is None:
        return DEFAULT_LOOKBACK
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_LOOKBACK
    if n < 1:
        return DEFAULT_LOOKBACK
    return min(n, MAX_LOOKBACK)


class ReportsView(BandScopedMixin, generic.TemplateView):
    template_name = "band/reports.html"


class CoverageRiskView(BandScopedMixin, generic.TemplateView):
    template_name = "band/coverage_risk.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        lookback = _parse_lookback(self.request)
        context["lookback"] = lookback
        context["report"] = get_coverage_risk(self.band, lookback=lookback)
        return context


class MissingPartsView(BandScopedMixin, generic.TemplateView):
    template_name = "band/missing_parts.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["report"] = get_missing_parts(self.band)
        return context


class DietaryRestrictionsView(BandScopedMixin, LoginRequiredMixin, generic.TemplateView):
    template_name = "band/dietary_restrictions.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        gig = resolve_gig(self.request.GET.get("gig"), band=self.band)
        statuses = resolve_statuses(
            gig=gig,
            status_key_present="status" in self.request.GET,
            raw_values=self.request.GET.getlist("status"),
        )
        context["gig"] = gig
        context["statuses"] = statuses or []
        context["status_labels"] = status_caption_labels(context["statuses"])
        context["status_fieldset_enabled"] = gig is not None
        context["members"] = dietary_restriction_members(
            gig=gig, statuses=statuses, band=self.band,
        )
        context["upcoming_gig_rows"] = gig_picker_rows(upcoming_gigs(self.band))
        context["past_gig_rows"] = gig_picker_rows(past_gigs(self.band))
        return context


class UpcomingDatesView(BandScopedMixin, LoginRequiredMixin, generic.TemplateView):
    template_name = "band/upcoming_dates.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["rows"] = upcoming_dates(self.band)
        return context


def health_check(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return JsonResponse({"status": "ok", "db": "connected"})
    except Exception:
        return JsonResponse({"status": "error", "db": "unreachable"}, status=500)


def get_instruments(request):
    instruments = list(Instrument.objects.all().order_by('order').values('id', 'name', 'quantity'))
    return JsonResponse({"instruments": instruments})
