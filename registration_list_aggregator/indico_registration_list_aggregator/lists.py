# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

import re
from operator import attrgetter

from sqlalchemy.orm import aliased, joinedload, selectinload, undefer

from indico.core import signals
from indico.core.db import db
from indico.core.db.sqlalchemy.util.queries import escape_like
from indico.core.plugins import url_for_plugin
from indico.modules.events.models.events import Event
from indico.modules.events.payment.models.transactions import PaymentTransaction, TransactionStatus
from indico.modules.events.registration.models.form_fields import RegistrationFormFieldData
from indico.modules.events.registration.models.forms import RegistrationForm
from indico.modules.events.registration.models.items import PersonalDataType, RegistrationFormItem
from indico.modules.events.registration.models.registrations import (
    Registration,
    RegistrationData,
    RegistrationState,
    RegistrationVisibility,
)
from indico.modules.events.registration.models.tags import RegistrationTag
from indico.modules.users import User
from indico.util.date_time import format_currency
from indico.util.signals import named_objects_from_signal, values_from_signal
from indico.web.flask.util import url_for


PERSONAL_DATA_COLUMNS = [
    PersonalDataType.title,
    PersonalDataType.first_name,
    PersonalDataType.last_name,
    PersonalDataType.position,
    PersonalDataType.affiliation,
    PersonalDataType.address,
    PersonalDataType.phone,
    PersonalDataType.country,
]
PERSONAL_DATA_KEYS = [f'field:{pd_type.internal_name}' for pd_type in PERSONAL_DATA_COLUMNS]
PAID_TRANSACTION_STATES = {TransactionStatus.successful, TransactionStatus.pending}


def _unique_titles(titles):
    unique = {}
    for title in titles:
        unique.setdefault(title.strip().casefold(), title.strip())
    return list(unique.values())


def _iso(dt):
    return dt.isoformat() if dt else None


def _column_sort_key(column, form_positions):
    is_plugin = column['key'].startswith('ext:')
    if column['group'] == 'personal_data':
        return (0, PERSONAL_DATA_KEYS.index(column['key']))
    if column['group'] == 'custom':
        return (1,)
    if column['group'] == 'form':
        return (2, form_positions[column['form_id']], is_plugin, column['label'].lower() if is_plugin else '')
    return (3, column['label'].lower())


def _yes_no_criterion(values, criterion):
    if set(values) == {'yes'}:
        return criterion
    if set(values) == {'no'}:
        return ~criterion
    return None


def _title_order(column, enum):
    members = sorted(enum, key=lambda member: str(member.title).lower())
    return db.case({member: position for position, member in enumerate(members)}, value=column)


def parse_filter_args(args):
    filters = {}
    for arg in args:
        key, __, value = arg.partition('=')
        filters.setdefault(key, []).append(value)
    return filters


class AllRegistrationsList:
    """The registrations of every form of one or more events, filtered, sorted and paginated in SQL."""

    def __init__(self, events, user):
        regforms = (
            RegistrationForm.query
            .filter(RegistrationForm.event_id.in_([event.id for event in events]), ~RegistrationForm.is_deleted)
            .options(
                joinedload(RegistrationForm.event),
                selectinload(RegistrationForm.form_items).joinedload(RegistrationFormItem.current_data),
            )
            .order_by(RegistrationForm.id)
            .all()
        )
        event_positions = {event.id: position for position, event in enumerate(events)}
        self.regforms = sorted(regforms, key=lambda regform: event_positions[regform.event_id])
        self._extra_criteria = {
            regform.id: values_from_signal(
                signals.event.filter_registration_list.send(regform, user=user), as_list=True
            )
            for regform in self.regforms
        }
        self._field_impls = {}
        self._choices = {}
        self._fields_by_column = {}
        self._column_by_field_id = {}
        for regform in self.regforms:
            for field in sorted(regform.active_fields, key=attrgetter('parent.position', 'parent.id', 'position')):
                if field.personal_data_type and field.personal_data_type not in PERSONAL_DATA_COLUMNS:
                    continue
                key = f'field:{field.internal_name}' if field.internal_name else f'field-id:{field.id}'
                self._fields_by_column.setdefault(key, []).append(field)
                self._column_by_field_id[field.id] = key

    def get_columns(self):
        columns = self._get_field_columns() + self._merge_plugin_columns(self._get_plugin_titles())
        return {
            'dynamic_columns': self._sort_columns(columns),
            'filter_options': self._get_filter_options(),
        }

    def get_rows(self, filters, search, sort, descending, page, per_page, columns=()):
        columns = set(columns)
        query = self._build_query().filter(*self._get_filter_criteria(filters, search))
        total = query.count()
        registrations, plugin_values = self._load_registrations(query, sort, descending, page, per_page, columns)
        rows = [
            {
                **self._get_field_values(registration, columns),
                **plugin_values.get(registration.id, {}),
                **self._serialize_registration(registration),
            }
            for registration in registrations
        ]
        return {'registrations': rows, 'total': total}

    def get_selection(self, filters, search):
        registrations = (
            self._build_query().filter(*self._get_filter_criteria(filters, search)).order_by(Registration.id).all()
        )
        moderated_form_ids = {regform.id for regform in self.regforms if regform.moderation_enabled}
        return [
            {
                'id': registration.id,
                'event_id': registration.event_id,
                'state_name': registration.state.name,
                'checked_in': registration.checked_in,
                'moderation_enabled': registration.registration_form_id in moderated_form_ids,
            }
            for registration in registrations
        ]

    def get_registrations(self, ids):
        return self._build_query().filter(Registration.id.in_(ids)).all()

    def _build_query(self):
        if not self.regforms:
            return Registration.query.filter(db.false())
        form_criteria = [
            db.and_(Registration.registration_form_id == regform.id, *self._extra_criteria[regform.id])
            for regform in self.regforms
        ]
        return Registration.query.filter(~Registration.is_deleted, db.or_(*form_criteria))

    def _get_filter_options(self):
        query = self._build_query()
        form_ids = {form_id for (form_id,) in query.with_entities(Registration.registration_form_id).distinct()}
        regforms = [regform for regform in self.regforms if regform.id in form_ids]
        events = list(dict.fromkeys(regform.event for regform in regforms))
        states = sorted(state for (state,) in query.with_entities(Registration.state).distinct())
        consents = sorted(consent for (consent,) in query.with_entities(Registration.consent_to_publish).distinct())
        tags = dict(
            query.join(Registration.tags).with_entities(RegistrationTag.title, RegistrationTag.color).distinct()
        )
        return {
            'events': [{'value': str(event.id), 'text': event.title} for event in events],
            'forms': [
                {
                    'value': str(regform.id),
                    'form_title': regform.title,
                    'event_title': regform.event.title,
                    'moderation_enabled': regform.moderation_enabled,
                }
                for regform in regforms
            ],
            'states': [{'value': state.name, 'text': state.title} for state in states],
            'consents': [{'value': consent.name, 'text': consent.title} for consent in consents],
            'tags': [
                {'value': title, 'text': title, 'color': color}
                for title, color in sorted(tags.items(), key=lambda tag: tag[0].lower())
            ],
        }

    def _get_filter_criteria(self, filters, search):
        criteria = []
        if ids := [int(value) for value in filters.get('event', []) if value.isdecimal()]:
            criteria.append(Registration.event_id.in_(ids))
        if ids := [int(value) for value in filters.get('form', []) if value.isdecimal()]:
            criteria.append(Registration.registration_form_id.in_(ids))
        if states := [
            RegistrationState[name] for name in filters.get('state', []) if name in RegistrationState.__members__
        ]:
            criteria.append(Registration.state.in_(states))
        if consents := [
            RegistrationVisibility[name]
            for name in filters.get('consent_to_publish', [])
            if name in RegistrationVisibility.__members__
        ]:
            criteria.append(Registration.consent_to_publish.in_(consents))
        if titles := filters.get('tags_present'):
            criteria.append(Registration.tags.any(RegistrationTag.title.in_(titles)))
        if titles := filters.get('tags_absent'):
            criteria.append(~Registration.tags.any(RegistrationTag.title.in_(titles)))
        yes_no_criteria = {
            'checked_in': Registration.checked_in,
            'participant_hidden': Registration.participant_hidden,
            'receipts': Registration.num_receipt_files > 0,
        }
        for key, criterion in yes_no_criteria.items():
            if (criterion := _yes_no_criterion(filters.get(key, []), criterion)) is not None:
                criteria.append(criterion)
        for key, captions in filters.items():
            if fields := [field for field in self._fields_by_column.get(key, []) if self._get_choices(field)]:
                criteria.append(self._get_field_filter_criterion(fields, captions))
        if match := re.fullmatch(r'#(\d+)', search):
            criteria.append(Registration.friendly_id == int(match.group(1)))
        elif search:
            pattern = f'%{escape_like(search)}%'
            criteria.append(
                db.or_(
                    (Registration.first_name + ' ' + Registration.last_name).ilike(pattern),
                    Registration.email.ilike(pattern),
                )
            )
        return criteria

    def _get_field_filter_criterion(self, fields, captions):
        field_criteria = []
        for field in fields:
            choices = self._get_choices(field)
            if not (choice_ids := [choice_id for choice_id, caption in choices.items() if caption in captions]):
                continue
            field_criterion = self._get_field_impl(field).create_sql_filter(choice_ids)
            field_criteria.append(
                Registration.data.any(
                    db.and_(
                        RegistrationData.field_data.has(RegistrationFormFieldData.field_id == field.id), field_criterion
                    )
                )
            )
        return db.or_(*field_criteria) if field_criteria else db.false()

    def _load_registrations(self, query, sort, descending, page, per_page, columns):
        query = query.options(
            selectinload(Registration.tags),
            selectinload(Registration.data)
            .joinedload(RegistrationData.field_data)
            .joinedload(RegistrationFormFieldData.field),
            selectinload(Registration.created_by),
            selectinload(Registration.transaction),
            undefer(Registration.num_receipt_files),
        )
        registrations = self._sort_query(query, sort, descending).offset((page - 1) * per_page).limit(per_page).all()
        registrations_by_form = {}
        for registration in registrations:
            registrations_by_form.setdefault(registration.registration_form_id, []).append(registration)
        plugin_values = {}
        for regform in self.regforms:
            if not (form_registrations := registrations_by_form.get(regform.id)):
                continue
            for key, item in self._get_plugin_items(regform):
                if key not in columns:
                    continue
                cells = item.load_data(form_registrations)
                for registration, cell in cells.items():
                    if text := str(cell.text_value):
                        plugin_values.setdefault(registration.id, {})[key] = text
        return registrations, plugin_values

    def _sort_query(self, query, sort, descending):
        if sort == 'event_title':
            query = query.join(Registration.event)
            expressions = [db.func.lower(Event.title)]
        elif sort == 'form_title':
            query = query.join(Registration.registration_form)
            expressions = [db.func.lower(RegistrationForm.title)]
        elif sort == 'created_by':
            creator = aliased(User)
            query = query.outerjoin(creator, Registration.created_by)
            expressions = [db.func.lower(creator.first_name), db.func.lower(creator.last_name)]
        elif sort == 'payment_date':
            query = query.outerjoin(Registration.transaction)
            expressions = [
                db.case((PaymentTransaction.status.in_(PAID_TRANSACTION_STATES), PaymentTransaction.timestamp))
            ]
        else:
            expressions = {
                'friendly_id': [Registration.friendly_id],
                'full_name': [db.func.lower(Registration.first_name), db.func.lower(Registration.last_name)],
                'email': [db.func.lower(Registration.email)],
                'registration_date': [Registration.submitted_dt],
                'modification_date': [Registration.modified_dt],
                'state': [_title_order(Registration.state, RegistrationState)],
                'checked_in': [Registration.checked_in],
                'checked_in_date': [Registration.checked_in_dt],
                'consent_to_publish': [_title_order(Registration.consent_to_publish, RegistrationVisibility)],
                'participant_hidden': [Registration.participant_hidden],
                'receipts_count': [Registration.num_receipt_files],
            }.get(sort, [Registration.friendly_id])
        order = [expr.desc().nullslast() if descending else expr.asc().nullsfirst() for expr in expressions]
        return query.order_by(*order, Registration.friendly_id, Registration.id)

    def _serialize_registration(self, registration):
        regform = registration.registration_form
        return {
            'id': registration.id,
            'friendly_id': registration.friendly_id,
            'full_name': registration.full_name,
            'details_url': url_for('event_registration.registration_details', registration),
            'email': registration.email,
            'event_id': regform.event.id,
            'event_title': regform.event.title,
            'event_url': url_for_plugin('registration_list_aggregator.all_registrations', regform.event),
            'form_title': regform.title,
            'form_url': url_for('event_registration.manage_reglist', regform),
            'state': registration.state.title,
            'state_name': registration.state.name,
            'moderation_enabled': regform.moderation_enabled,
            'timezone': regform.event.timezone,
            'registration_date': _iso(registration.submitted_dt),
            'modification_date': _iso(registration.modified_dt),
            'checked_in': registration.checked_in,
            'checked_in_date': _iso(registration.checked_in_dt),
            'tags': [{'title': tag.title, 'color': tag.color} for tag in registration.tags],
            'price': format_currency(registration.price, registration.currency),
            'payment_date': _iso(registration.payment_dt),
            'created_by': registration.created_by.full_name if registration.created_by else '',
            'visibility': registration.visibility.title,
            'consent_to_publish': registration.consent_to_publish.title,
            'participant_hidden': registration.participant_hidden,
            'receipts_count': registration.num_receipt_files,
        }

    def _get_field_columns(self):
        columns = []
        for key, fields in self._fields_by_column.items():
            regform = fields[0].registration_form if key.startswith('field-id:') else None
            if key in PERSONAL_DATA_KEYS:
                group = 'personal_data'
            elif regform:
                group = 'form'
            else:
                group = 'custom'
            titles = [field.title for field in fields]
            filter_options = None
            for field in fields:
                if (choices := self._get_choices(field)) is not None:
                    filter_options = filter_options or []
                    for caption in choices.values():
                        if caption not in filter_options:
                            filter_options.append(caption)
            columns.append(self._make_column(key, titles, group, regform, filter_options))
        return columns

    def _get_choices(self, field):
        if field.id not in self._choices:
            choices = self._get_field_impl(field).filter_choices
            self._choices[field.id] = (
                None if choices is None else {str(choice_id): str(caption) for choice_id, caption in choices.items()}
            )
        return self._choices[field.id]

    def _get_plugin_titles(self):
        titles = {}
        for regform in self.regforms:
            for key, item in self._get_plugin_items(regform):
                titles.setdefault(key, []).append((str(item.title), regform))
        return titles

    def _get_plugin_items(self, regform):
        items = named_objects_from_signal(signals.event.registrant_list_items.send(regform))
        return [
            (f'ext:{name}', item)
            for name, item_cls in items.items()
            if not (item := item_cls(regform.event, regform)).filter_only
        ]

    def _merge_plugin_columns(self, plugin_titles):
        columns = []
        for key, entries in plugin_titles.items():
            titles = [title for title, __ in entries]
            if len(entries) == 1:
                columns.append(self._make_column(key, titles, 'form', entries[0][1]))
            else:
                columns.append(self._make_column(key, titles, 'other'))
        return columns

    def _make_column(self, key, titles, group, regform=None, filter_options=None):
        return {
            'key': key,
            'label': ' / '.join(_unique_titles(titles)),
            'group': group,
            'form_id': regform.id if regform else None,
            'form_title': regform.title if regform else None,
            'event_id': regform.event.id if regform else None,
            'event_title': regform.event.title if regform else None,
            'filter_options': filter_options,
        }

    def _sort_columns(self, columns):
        form_positions = {regform.id: position for position, regform in enumerate(self.regforms)}
        return sorted(columns, key=lambda column: _column_sort_key(column, form_positions))

    def _get_field_impl(self, field):
        if (impl := self._field_impls.get(field.id)) is None:
            impl = self._field_impls[field.id] = field.field_impl
        return impl

    def _get_field_values(self, registration, columns):
        values = {}
        for data in registration.data:
            if (key := self._column_by_field_id.get(data.field_data.field_id)) not in columns:
                continue
            value = self._get_field_impl(data.field_data.field).get_friendly_data(data, for_humans=True)
            if value is not None and (text := str(value)):
                values[key] = text
        return values
