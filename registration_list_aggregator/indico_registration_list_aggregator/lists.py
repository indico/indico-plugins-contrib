# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

import re
from operator import attrgetter

from sqlalchemy.orm import aliased, selectinload, undefer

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


# Personal data fields that get a column, in core's order. Email and picture are left out:
# email already has its own column and a picture doesn't fit in a table cell.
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
# A registration counts as paid when its transaction is in one of these states (core's `Registration.is_paid`)
PAID_TRANSACTION_STATES = {TransactionStatus.successful, TransactionStatus.pending}


def _unique_titles(titles):
    """Return the titles without repeats, ignoring case and surrounding spaces, e.g. ['Diet', 'diet '] -> ['Diet'].

    The first spelling wins, so the label uses the title of the first form that has the field.
    """
    # normalized title -> title as shown; dicts keep the order keys were added in
    unique = {}
    for title in titles:
        unique.setdefault(title.strip().casefold(), title.strip())
    return list(unique.values())


def _iso(dt):
    """Return the date in ISO format for the page, which shows it in the user's language, or None."""
    return dt.isoformat() if dt else None


def _column_sort_key(column, form_positions):
    """Return the sort key of a column, see `AllRegistrationsList._sort_columns`.

    :param form_positions: {form id: position of the form in the list}
    """
    is_plugin = column['key'].startswith('ext:')
    if column['group'] == 'personal_data':
        return (0, PERSONAL_DATA_KEYS.index(column['key']))
    if column['group'] == 'custom':
        # sorted() is stable, so these keep the order of their forms
        return (1,)
    if column['group'] == 'form':
        # plugins send their items in no particular order; sorting by label keeps "X: Type" next to
        # "X: Affiliation", while fields keep their order in the form
        return (2, form_positions[column['form_id']], is_plugin, column['label'].lower() if is_plugin else '')
    return (3, column['label'].lower())


def _yes_no_criterion(values, criterion):
    """Return the criterion of a Yes/No filter: `criterion` for Yes, its opposite for No.

    With both (or neither) selected every registration matches, so there's nothing to filter: `None`.
    """
    if set(values) == {'yes'}:
        return criterion
    if set(values) == {'no'}:
        return ~criterion
    return None


def _title_order(column, enum):
    """Return an expression to sort an enum column by its members' titles, which the page shows.

    The column stores numbers (e.g. 1 for "Completed"), and their order has nothing to do with the alphabet.
    """
    members = sorted(enum, key=lambda member: str(member.title).lower())
    return db.case({member: position for position, member in enumerate(members)}, value=column)


def parse_filter_args(args):
    """Return the selected filter options the page sends as ``filter=<key>=<value>`` query args.

    E.g. ``['state=complete', 'state=pending', 'field:country=Portugal']`` becomes
    ``{'state': ['complete', 'pending'], 'field:country': ['Portugal']}``. Keys never contain ``=``, so the
    first one separates key and value; values may contain more of them.
    """
    filters = {}
    for arg in args:
        key, __, value = arg.partition('=')
        filters.setdefault(key, []).append(value)
    return filters


class AllRegistrationsList:
    """The registrations of all the forms of one or more events, with their columns, as sent to React.

    Like core's `RegistrationListGenerator` (registration/lists.py), but for every form at once and without
    column selection: the page shows and hides the columns in the browser. Filtering, searching, sorting and
    cutting the list into pages happen here, in SQL, so only one page of rows is built and sent.
    The event dashboard passes its event; the category dashboard every event of the category.
    """

    def __init__(self, events, user):
        # Every form of every event, in event order and then in the order the event's forms were created, with
        # their fields and the fields' settings (e.g. a field's choices, for the filters): two queries, instead of
        # one per event, one per form and one per field.
        regforms = (
            RegistrationForm.query
            .filter(RegistrationForm.event_id.in_([event.id for event in events]), ~RegistrationForm.is_deleted)
            .options(selectinload(RegistrationForm.form_items).joinedload(RegistrationFormItem.current_data))
            .order_by(RegistrationForm.id)
            .all()
        )
        event_positions = {event.id: position for position, event in enumerate(events)}
        self.regforms = sorted(regforms, key=lambda regform: event_positions[regform.event_id])  # keeps the id order
        # form id -> the same restrictions core's registration list applies to the user's view of that form
        # (e.g. focal points only see their own registrations), as SQL criteria
        self._extra_criteria = {
            regform.id: values_from_signal(
                signals.event.filter_registration_list.send(regform, user=user), as_list=True
            )
            for regform in self.regforms
        }
        # field id -> field type implementation, see `_get_field_impl`
        self._field_impls = {}
        # field id -> filter options of the field, see `_get_choices`
        self._choices = {}
        # which column each field's answers go to (see `_get_field_columns`), both ways
        # column key -> [fields]
        self._fields_by_column = {}
        # field id -> column key
        self._column_by_field_id = {}
        for regform in self.regforms:
            # in the order they appear in the form: `position` only counts within a section, so `active_fields`
            # alone would mix the sections (all the 1st fields, then all the 2nd ones...); the section's id keeps
            # its fields together even if two sections have the same position
            for field in sorted(regform.active_fields, key=attrgetter('parent.position', 'parent.id', 'position')):
                if field.personal_data_type and field.personal_data_type not in PERSONAL_DATA_COLUMNS:
                    continue
                key = f'field:{field.internal_name}' if field.internal_name else f'field-id:{field.id}'
                self._fields_by_column.setdefault(key, []).append(field)
                self._column_by_field_id[field.id] = key

    def get_columns(self):
        """Return the form field and plugin columns and the options of the filters.

        They're the same for every page, sort and filter, and building them for a big category takes a while,
        so the page loads them separately from the rows: when it opens, and again after an action.
        """
        columns = self._get_field_columns() + self._merge_plugin_columns(self._get_plugin_titles())
        return {
            'dynamic_columns': self._sort_columns(columns),
            'filter_options': self._get_filter_options(),
        }

    def get_rows(self, filters, search, sort, descending, page, per_page):
        """Return one page of the rows matching the filters and the search, sorted, and how many match in total.

        :param filters: {filter key: [selected option values]}, see `parse_filter_args`
        :param search: the text of the search box
        :param sort: the key of the column to sort by, see `_sort_query`
        :param descending: whether to sort in descending order
        :param page: the page to return, starting at 1
        :param per_page: how many rows a page has
        """
        query = self._build_query().filter(*self._get_filter_criteria(filters, search))
        total = query.count()
        registrations, plugin_values = self._load_registrations(query, sort, descending, page, per_page)
        # Rows only get the field/plugin columns they have a value for: with many forms most columns are empty in
        # most rows (another form's fields), and sending them all made the data ~3x bigger. React treats a missing
        # value as empty.
        rows = [
            {
                **self._get_field_values(registration),
                **plugin_values.get(registration.id, {}),
                **self._serialize_registration(registration),
            }
            for registration in registrations
        ]
        # total: the rows matching the filters, on all the pages
        return {'registrations': rows, 'total': total}

    def get_selection(self, filters, search):
        """Return every registration matching the filters and the search, with only what the actions need.

        For "select all N registrations": the page only has the rows of one page, but the actions (check-in,
        moderation) need every selected registration's form, event and state.
        """
        regforms = {regform.id: regform for regform in self.regforms}
        registrations = (
            self._build_query().filter(*self._get_filter_criteria(filters, search)).order_by(Registration.id).all()
        )
        return [
            {
                'id': registration.id,
                'event_id': registration.event_id,
                'form_id': registration.registration_form_id,
                'form_moderation_enabled': regforms[registration.registration_form_id].moderation_enabled,
                'state_name': registration.state.name,
                'checked_in': registration.checked_in,
            }
            for registration in registrations
        ]

    def _build_query(self):
        """Return a query for every registration of the list.

        One query for all the forms: each form's registrations, narrowed by that form's extra criteria.
        """
        if not self.regforms:
            return Registration.query.filter(db.false())
        form_criteria = [
            db.and_(Registration.registration_form_id == regform.id, *self._extra_criteria[regform.id])
            for regform in self.regforms
        ]
        return Registration.query.filter(~Registration.is_deleted, db.or_(*form_criteria))

    def _get_filter_options(self):
        """Return the options of the filters that aren't form fields, e.g. the states and the tags.

        They only offer values some registration of the list has (e.g. only the states registrations are in),
        so they're read from the database: once the list is paginated, the page alone won't have them all.
        """
        query = self._build_query()
        form_ids = {form_id for (form_id,) in query.with_entities(Registration.registration_form_id).distinct()}
        regforms = [regform for regform in self.regforms if regform.id in form_ids]
        events = list(dict.fromkeys(regform.event for regform in regforms))  # unique, keeping the order
        states = sorted(state for (state,) in query.with_entities(Registration.state).distinct())
        consents = sorted(consent for (consent,) in query.with_entities(Registration.consent_to_publish).distinct())
        # tags belong to an event, so the same title can come from several events: one option per title
        tags = dict(
            query.join(Registration.tags).with_entities(RegistrationTag.title, RegistrationTag.color).distinct()
        )
        return {
            'events': [{'value': str(event.id), 'text': event.title} for event in events],
            # the page builds the text: on the category page it adds the event's title
            # `moderation_enabled`: the page shows the Moderation button if any form of the whole list has it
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
        """Return the SQL criteria of the selected filters and the search text (all of them must match).

        Within a filter, selecting several options means any of them.
        Values the page can't have sent (e.g. an unknown state) are ignored instead of failing.
        """
        criteria = []
        if ids := [int(value) for value in filters.get('event', []) if value.isdigit()]:
            criteria.append(Registration.event_id.in_(ids))
        if ids := [int(value) for value in filters.get('form', []) if value.isdigit()]:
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
            'receipts': Registration.num_receipt_files > 0,  # what the "Has documents" column shows
        }
        for key, criterion in yes_no_criteria.items():
            if (criterion := _yes_no_criterion(filters.get(key, []), criterion)) is not None:
                criteria.append(criterion)
        for key, captions in filters.items():
            # the fields of that column that can be filtered (none if `key` isn't a field column)
            if fields := [field for field in self._fields_by_column.get(key, []) if self._get_choices(field)]:
                criteria.append(self._get_field_filter_criterion(fields, captions))
        if match := re.fullmatch(r'#(\d+)', search):
            criteria.append(Registration.friendly_id == int(match.group(1)))
        elif search:
            # part of the name or of the email, ignoring case
            pattern = f'%{escape_like(search)}%'
            criteria.append(
                db.or_(
                    (Registration.first_name + ' ' + Registration.last_name).ilike(pattern),
                    Registration.email.ilike(pattern),
                )
            )
        return criteria

    def _get_field_filter_criterion(self, fields, captions):
        """Return the SQL criterion of a form field filter: an answer with one of the selected captions.

        The column can merge fields of several forms (`fields`), where the same caption has a different
        choice id, so each field gets its own criterion, built by core's field type (`create_sql_filter`) like
        core's registration list does.
        """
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
        # no field has any of the captions (e.g. options of a field that was deleted meanwhile): nothing matches
        return db.or_(*field_criteria) if field_criteria else db.false()

    def _load_registrations(self, query, sort, descending, page, per_page):
        """Load one page of the registrations of `query`, sorted, and the values of the columns plugins add to them.

        :return: a list of registrations and a {registration id: {column key: text}} dict
        """
        # one query for all the forms, so the database sorts them all together and cuts the page out
        query = query.options(
            selectinload(Registration.tags),
            # the answers, needed to compute the price
            selectinload(Registration.data)
            .joinedload(RegistrationData.field_data)
            .joinedload(RegistrationFormFieldData.field),
            selectinload(Registration.created_by),
            selectinload(Registration.transaction),  # for the payment date
            undefer(Registration.num_receipt_files),
        )
        registrations = self._sort_query(query, sort, descending).offset((page - 1) * per_page).limit(per_page).all()
        # plugins compute their columns for one form at a time, like in core's list of each form: only the forms
        # with registrations on this page
        registrations_by_form = {}
        for registration in registrations:
            registrations_by_form.setdefault(registration.registration_form_id, []).append(registration)
        plugin_values = {}
        for regform in self.regforms:
            if not (form_registrations := registrations_by_form.get(regform.id)):
                continue
            for key, item in self._get_plugin_items(regform):
                cells = item.load_data(form_registrations)  # {registration: RegistrationListColumn}
                # the cell content may be HTML; text_value is the plain text core uses for sorting
                for registration, cell in cells.items():
                    # empty cells are left out, see get_rows
                    if text := str(cell.text_value):
                        plugin_values.setdefault(registration.id, {})[key] = text
        return registrations, plugin_values

    def _sort_query(self, query, sort, descending):
        """Return the query sorted by the column with the key `sort` (by ID if it can't be sorted on).

        Empty values first when ascending, last when descending, and rows with the same value by ID. Only the
        fixed columns can be sorted: price, visibility and the form field and plugin columns are computed in
        Python, so the database can't sort on them.
        """
        if sort == 'event_title':
            query = query.join(Registration.event)
            expressions = [db.func.lower(Event.title)]
        elif sort == 'form_title':
            query = query.join(Registration.registration_form)
            expressions = [db.func.lower(RegistrationForm.title)]
        elif sort == 'created_by':
            # `Registration.user` is a User too, so this join needs its own name
            creator = aliased(User)
            query = query.outerjoin(creator, Registration.created_by)
            expressions = [db.func.lower(creator.first_name), db.func.lower(creator.last_name)]
        elif sort == 'payment_date':
            query = query.outerjoin(Registration.transaction)
            # like `Registration.payment_dt`: the transaction's time, but only if it counts as paid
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
        # same value: by ID, and since IDs repeat across events (every event has a #1), by database id last
        return query.order_by(*order, Registration.friendly_id, Registration.id)

    def _serialize_registration(self, registration):
        """Return the columns every registration has, whatever its form."""
        regform = registration.registration_form
        return {
            'id': registration.id,
            'friendly_id': registration.friendly_id,
            'full_name': registration.full_name,
            'email': registration.email,
            'event_id': regform.event.id,
            'event_title': regform.event.title,
            'event_url': url_for_plugin('registration_list_aggregator.all_registrations', regform.event),
            'form_id': regform.id,
            'form_title': regform.title,
            'form_moderation_enabled': regform.moderation_enabled,
            'form_url': url_for('event_registration.manage_reglist', regform),  # the form's registration list
            'state': registration.state.title,
            # e.g. 'pending'; the title above is translated
            'state_name': registration.state.name,
            # the dates in ISO format; the page shows them in this timezone, the registration's event's
            'timezone': regform.event.timezone,
            'registration_date': _iso(registration.submitted_dt),
            'modification_date': _iso(registration.modified_dt),
            'checked_in': registration.checked_in,
            'checked_in_date': _iso(registration.checked_in_dt),
            'tags': [{'title': tag.title, 'color': tag.color} for tag in registration.tags],
            'price': format_currency(registration.price, registration.currency),  # like render_price()
            'payment_date': _iso(registration.payment_dt),
            'created_by': registration.created_by.full_name if registration.created_by else '',
            'visibility': registration.visibility.title,
            'consent_to_publish': registration.consent_to_publish.title,
            'participant_hidden': registration.participant_hidden,
            'receipts_count': registration.num_receipt_files,
        }

    def _get_field_columns(self):
        """Return the columns for the form fields, and which column each field's answers go to.

        Fields with the same internal name share a column (personal data fields always have one, e.g.
        `country`). Within an event, Indico only allows the same internal name on fields of the same type; across
        events nothing prevents e.g. a number field and a text field with the same name, so a column may mix
        both.
        Fields without an internal name get a column of their own, in their form's group.

        Fields that can be filtered (choices, checkboxes, country...) also get the options of their filter.
        They are captions, not ids: choice ids are random per form, so "M" in one form and "M" in another
        only match by caption.

        :return: a list of column dicts (see `_make_column`)
        """
        columns = []
        for key, fields in self._fields_by_column.items():
            # a field without an internal name has a column of its own, in its form's group
            regform = fields[0].registration_form if key.startswith('field-id:') else None
            if key in PERSONAL_DATA_KEYS:
                group = 'personal_data'
            elif regform:
                group = 'form'
            else:
                group = 'custom'
            # e.g. "Diet" in one form and "Dietary requirements" in another (repeats are removed in _make_column)
            titles = [field.title for field in fields]
            # stays None if no field of the column can be filtered
            filter_options = None
            for field in fields:
                if (choices := self._get_choices(field)) is not None:
                    filter_options = filter_options or []
                    filter_options += [caption for caption in choices.values() if caption not in filter_options]
            columns.append(self._make_column(key, titles, group, regform, filter_options))
        return columns

    def _get_choices(self, field):
        """Return the filter options of a field that can be filtered (choices, country...), or None.

        As {choice id: caption}, both strings. Computed once per field and only when needed: it's slow for
        some field types (e.g. the country list, or a query for sessions), and a big category has many fields.
        """
        if field.id not in self._choices:
            choices = self._get_field_impl(field).filter_choices
            self._choices[field.id] = (
                None if choices is None else {str(choice_id): str(caption) for choice_id, caption in choices.items()}
            )
        return self._choices[field.id]

    def _get_plugin_titles(self):
        """Return the titles of the columns plugins add to each form, as {column key: [(title, regform), ...]}."""
        titles = {}
        for regform in self.regforms:
            for key, item in self._get_plugin_items(regform):
                titles.setdefault(key, []).append((str(item.title), regform))
        return titles

    def _get_plugin_items(self, regform):
        """Return the columns plugins add to core's registration list of the form (`registrant_list_items`).

        :return: (column key, list item) for each column, leaving out the items that are only filters
        """
        items = named_objects_from_signal(signals.event.registrant_list_items.send(regform))
        return [
            (f'ext:{name}', item)
            for name, item_cls in items.items()
            if not (item := item_cls(regform.event, regform)).filter_only
        ]

    def _merge_plugin_columns(self, plugin_titles):
        """Return the plugin columns: those with the same name in several forms share one, like fields with an
        internal name.

        A column that only exists in one form goes in that form's group, like fields without an internal name.
        """
        columns = []
        for key, entries in plugin_titles.items():
            titles = [title for title, __ in entries]
            if len(entries) == 1:
                columns.append(self._make_column(key, titles, 'form', entries[0][1]))
            else:
                columns.append(self._make_column(key, titles, 'other'))
        return columns

    def _make_column(self, key, titles, group, regform=None, filter_options=None):
        """Return a column for React.

        The Columns menu shows it under its group's header (the form's title for the 'form' group).
        """
        return {
            'key': key,
            'label': ' / '.join(_unique_titles(titles)),
            # 'personal_data', 'custom', 'form' or 'other'
            'group': group,
            'form_id': regform.id if regform else None,
            'form_title': regform.title if regform else None,
            # the category page groups these by event
            'event_id': regform.event.id if regform else None,
            # form titles repeat across events
            'event_title': regform.event.title if regform else None,
            # None if the column can't be filtered
            'filter_options': filter_options,
        }

    def _sort_columns(self, columns):
        """Order the columns group by group, which is also the order of the headers in the Columns menu.

        Personal data in core's order, then the fields shared by several forms, then each form's own fields
        followed by its plugin columns, then plugin columns shared by several forms.
        """
        form_positions = {regform.id: position for position, regform in enumerate(self.regforms)}
        return sorted(columns, key=lambda column: _column_sort_key(column, form_positions))

    def _get_field_impl(self, field):
        """Return the field's type implementation (text, choices, number...), created once per field.

        Core's `field.field_impl` creates a new one on every access (through a signal); the answers shown in a
        page and the filters use it for many fields and answers.
        """
        if (impl := self._field_impls.get(field.id)) is None:
            impl = self._field_impls[field.id] = field.field_impl
        return impl

    def _get_field_values(self, registration):
        """Return the registrant's answers, keyed like the columns, e.g. {'field:country': 'Portugal'}."""
        values = {}
        for data in registration.data:
            if not (key := self._column_by_field_id.get(data.field_data.field_id)):
                continue
            # not `data.get_friendly_data()`, which creates the field's implementation again for every answer
            value = self._get_field_impl(data.field_data.field).get_friendly_data(data, for_humans=True)
            # some fields give a lazy translation (e.g. "Yes"), which has to become plain text for React;
            # unanswered fields are left out (see get_rows)
            if value is not None and (text := str(value)):
                values[key] = text
        return values
