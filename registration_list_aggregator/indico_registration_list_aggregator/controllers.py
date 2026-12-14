# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from flask import jsonify, session
from webargs import fields, validate

from indico.core import signals
from indico.core.db import db
from indico.core.errors import IndicoError
from indico.modules.categories.controllers.base import RHManageCategoryBase
from indico.modules.events import Event
from indico.modules.events.features import features_event_settings
from indico.modules.events.features.util import is_feature_enabled
from indico.modules.events.registration import logger
from indico.modules.events.registration.controllers.management import RHManageRegFormsBase
from indico.modules.events.registration.models.registrations import RegistrationState
from indico.modules.events.registration.notifications import notify_registration_state_update
from indico.web.args import use_kwargs

from indico_registration_list_aggregator.lists import AllRegistrationsList, parse_filter_args
from indico_registration_list_aggregator.views import WPAllRegistrations, WPCategoryRegistrations


LIST_PERMISSIONS = ('registration', 'registration_moderation', 'registration_checkin', 'registration_edit')
CHECK_IN_PERMISSIONS = ('registration', 'registration_checkin')
MODERATION_PERMISSIONS = ('registration', 'registration_moderation')
PAGE_SIZES = (25, 50, 100, 200)
FILTER_ARGS = {
    'filters': fields.List(fields.Str(), data_key='filter', load_default=lambda: []),
    'search': fields.Str(data_key='q', load_default=''),
}
LIST_ARGS = FILTER_ARGS | {
    'sort': fields.Str(load_default='friendly_id'),
    'direction': fields.Str(load_default='asc', validate=validate.OneOf(['asc', 'desc'])),
    'page': fields.Int(load_default=1, validate=validate.Range(min=1)),
    'per_page': fields.Int(load_default=50, validate=validate.OneOf(PAGE_SIZES)),
    'columns': fields.List(fields.Str(), data_key='column', load_default=lambda: []),
}
MODERATION_ARGS = {
    'registration_ids': fields.List(fields.Int(), required=True),
    'action': fields.Str(required=True, validate=validate.OneOf(['approve', 'reject', 'reset'])),
    'rejection_reason': fields.Str(load_default=''),
    'attach_rejection_reason': fields.Bool(load_default=False),
}


def _get_category_events(category):
    """Return the events of the category and its subcategories that have a registration form, the newest first."""
    events = (
        Event.query
        .filter(Event.category_chain_overlaps(category.id), ~Event.is_deleted, Event.registration_forms.any())
        .order_by(Event.start_dt.desc())
        .all()
    )
    features_event_settings.preload_bulk({event.id for event in events})
    return [event for event in events if is_feature_enabled(event, 'registration')]


def _moderate(events, registration_ids, action, rejection_reason, attach_rejection_reason):
    changed = skipped = locked = 0
    for registration in AllRegistrationsList(events, session.user).get_registrations(registration_ids):
        if registration.event.is_locked:
            locked += 1
            continue
        if action == 'reset':
            if not registration.registration_form.moderation_enabled:
                skipped += 1
                continue
            before = (registration.state, registration.checked_in)
            try:
                registration.reset_state()
            except IndicoError:
                skipped += 1
                continue
            if (registration.state, registration.checked_in) == before:
                skipped += 1
                continue
        else:
            if registration.state != RegistrationState.pending:
                skipped += 1
                continue
            if action == 'approve':
                registration.update_state(approved=True)
            else:
                registration.rejection_reason = rejection_reason
                registration.update_state(rejected=True)
            db.session.flush()
            notify_registration_state_update(
                registration, attach_rejection_reason=attach_rejection_reason, from_management=True
            )
            status = 'approved' if action == 'approve' else 'rejected'
            logger.info('Registration %s was %s by %s', registration, status, session.user)
        changed += 1
    db.session.flush()
    return jsonify(changed=changed, skipped=skipped, locked=locked)


def _rows(events, filters, search, sort, direction, page, per_page, columns):
    registrations_list = AllRegistrationsList(events, session.user)
    return jsonify(
        registrations_list.get_rows(
            parse_filter_args(filters),
            search,
            sort,
            descending=(direction == 'desc'),
            page=page,
            per_page=per_page,
            columns=columns,
        )
    )


def _selection(events, filters, search):
    registrations_list = AllRegistrationsList(events, session.user)
    return jsonify(registrations_list.get_selection(parse_filter_args(filters), search))


class RHAllRegistrations(RHManageRegFormsBase):
    """Display the list of all the registrations of the event."""

    PERMISSION = LIST_PERMISSIONS

    def _process(self):
        return WPAllRegistrations.render_template('all_registrations.html', self.event)


class RHAllRegistrationsData(RHManageRegFormsBase):
    """Return one page of the event's registrations matching the filters, as JSON."""

    PERMISSION = LIST_PERMISSIONS

    @use_kwargs(LIST_ARGS, location='query')
    def _process(self, **kwargs):
        return _rows([self.event], **kwargs)


class RHAllRegistrationsColumns(RHManageRegFormsBase):
    """Return the columns and the filter options of the event's list, as JSON."""

    PERMISSION = LIST_PERMISSIONS

    def _process(self):
        return jsonify(AllRegistrationsList([self.event], session.user).get_columns())


class RHAllRegistrationsSelection(RHManageRegFormsBase):
    """Return every registration of the event matching the filters, for "select all"."""

    PERMISSION = LIST_PERMISSIONS

    @use_kwargs(FILTER_ARGS, location='query')
    def _process(self, **kwargs):
        return _selection([self.event], **kwargs)


class RHAllRegistrationsCheckIn(RHManageRegFormsBase):
    """Set or reset the check-in of the selected registrations of the event."""

    PERMISSION = CHECK_IN_PERMISSIONS

    @use_kwargs({
        'registration_ids': fields.List(fields.Int(), required=True),
        'checked_in': fields.Bool(required=True),
    })
    def _process(self, registration_ids, checked_in):
        changed = skipped = 0
        registrations_list = AllRegistrationsList([self.event], session.user)
        for registration in registrations_list.get_registrations(registration_ids):
            if registration.state not in (RegistrationState.complete, RegistrationState.unpaid):
                skipped += 1
                continue
            registration.checked_in = checked_in
            signals.event.registration_checkin_updated.send(registration)
            changed += 1
        return jsonify(changed=changed, skipped=skipped)


class RHAllRegistrationsModerate(RHManageRegFormsBase):
    """Approve, reject or reset the selected registrations of the event."""

    PERMISSION = MODERATION_PERMISSIONS

    @use_kwargs(MODERATION_ARGS)
    def _process(self, **kwargs):
        return _moderate([self.event], **kwargs)


class RHCategoryRegistrations(RHManageCategoryBase):
    """Display the list of the registrations of the category and its subcategories."""

    def _process(self):
        return WPCategoryRegistrations.render_template(
            'category_registrations.html', self.category, 'registration_list_aggregator'
        )


class RHCategoryRegistrationsData(RHManageCategoryBase):
    """Return one page of the category's registrations matching the filters, as JSON."""

    @use_kwargs(LIST_ARGS, location='query')
    def _process(self, **kwargs):
        return _rows(_get_category_events(self.category), **kwargs)


class RHCategoryRegistrationsColumns(RHManageCategoryBase):
    """Return the columns and the filter options of the category's list, as JSON."""

    def _process(self):
        return jsonify(AllRegistrationsList(_get_category_events(self.category), session.user).get_columns())


class RHCategoryRegistrationsSelection(RHManageCategoryBase):
    """Return every registration of the category matching the filters, for "select all"."""

    @use_kwargs(FILTER_ARGS, location='query')
    def _process(self, **kwargs):
        return _selection(_get_category_events(self.category), **kwargs)


class RHCategoryRegistrationsModerate(RHManageCategoryBase):
    """Approve, reject or reset the selected registrations of the category."""

    @use_kwargs(MODERATION_ARGS)
    def _process(self, **kwargs):
        return _moderate(_get_category_events(self.category), **kwargs)
