# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from decimal import Decimal

from sqlalchemy.orm import selectinload, undefer

from indico.core import signals
from indico.core.plugins import url_for_plugin
from indico.modules.events.registration.models.form_fields import RegistrationFormFieldData
from indico.modules.events.registration.models.items import PersonalDataType
from indico.modules.events.registration.models.registrations import Registration, RegistrationData
from indico.util.date_time import format_currency, format_datetime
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


def _unique_titles(titles):
    """The titles without repeats, ignoring case and surrounding spaces, e.g. ['Diet', 'diet '] -> ['Diet'].

    The first spelling wins, so the label uses the title of the first form that has the field.
    """
    unique = {}  # normalized title -> title as shown; dicts keep the order keys were added in
    for title in titles:
        unique.setdefault(title.strip().casefold(), title.strip())
    return list(unique.values())


def _format_dt(dt, tzinfo):
    """Readable date in the given (event's) timezone, or '' if there is no date."""
    return format_datetime(dt, timezone=tzinfo) if dt else ''


def _iso(dt):
    """Sortable timestamp, or '' if there is no date."""
    return dt.isoformat() if dt else ''


class AllRegistrationsList:
    """The registrations of all the forms of one or more events, with their columns, as sent to React.

    Like core's `RegistrationListGenerator` (registration/lists.py), but for every form at once and without
    any server-side filtering or column selection: the page does that in the browser.
    The event dashboard passes its event; the category dashboard every event of the category.
    """

    def __init__(self, events, user):
        self.user = user  # whose list it is: some plugins restrict what a user sees (e.g. focal points)
        # every form of every event, in event order and then in the order the event's forms were created
        # (`registration_forms` has no order of its own: the database may return them in any order)
        self.regforms = [regform for event in events
                         for regform in sorted(event.registration_forms, key=lambda regform: regform.id)]
        self._field_impls = {}  # field id -> field type implementation, see `_get_field_impl`
        # filled in get_data, see `_get_field_columns`
        self._column_by_field_id = {}  # field id -> key of the column its answers go to
        self._choices_by_field_id = {}  # field id -> {choice id: caption}, only for filterable fields

    def get_data(self):
        """The rows of the list and the form field/plugin columns."""
        registrations, plugin_titles, plugin_values = self._load_registrations()
        field_columns, self._column_by_field_id, self._choices_by_field_id = self._get_field_columns()
        dynamic_columns = self._sort_columns(field_columns + self._merge_plugin_columns(plugin_titles))
        # Rows only get the field/plugin columns they have a value for: with many forms most columns are empty in
        # most rows (another form's fields), and sending them all made the data ~3x bigger. React treats a missing
        # value as empty.
        rows = [
            {
                **self._get_field_values(registration),
                **plugin_values.get(registration.id, {}),
                # the selected options of filterable fields, e.g. {'field:country': ['Portugal']}
                'field_choices': self._get_field_choices(registration),
                **self._serialize_registration(registration),
            }
            for registration in registrations
        ]
        return {'registrations': rows, 'dynamic_columns': dynamic_columns}

    def _load_registrations(self):
        """The registrations of every form, and the values of the columns plugins add to them.

        :return: a list of registrations, a {column key: [(title, regform), ...]} dict and a
                 {registration id: {column key: text}} dict
        """
        registrations = []
        plugin_titles = {}
        plugin_values = {}
        for regform in self.regforms:
            # same restrictions core's registration list applies (e.g. focal points only see their own)
            extra_criteria = values_from_signal(
                signals.event.filter_registration_list.send(regform, user=self.user), as_list=True
            )
            form_registrations = (Registration.query
                                  .with_parent(regform)
                                  .filter(~Registration.is_deleted, *extra_criteria)
                                  .options(selectinload(Registration.tags),
                                           # the answers, needed to compute the price
                                           selectinload(Registration.data)
                                           .joinedload(RegistrationData.field_data)
                                           .joinedload(RegistrationFormFieldData.field),
                                           selectinload(Registration.created_by),
                                           selectinload(Registration.transaction),  # for the payment date
                                           undefer(Registration.num_receipt_files))
                                  .all())
            registrations += form_registrations
            for key, title, values in self._get_plugin_items(regform, form_registrations):
                plugin_titles.setdefault(key, []).append((title, regform))
                for registration_id, text in values.items():
                    plugin_values.setdefault(registration_id, {})[key] = text
        return registrations, plugin_titles, plugin_values

    def _serialize_registration(self, registration):
        """The columns every registration has, whatever its form."""
        regform = registration.registration_form
        price = self._get_price(registration)
        tzinfo = regform.event.tzinfo  # dates are shown in the timezone of the registration's event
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
            'state_name': registration.state.name,  # e.g. 'pending'; the title above is translated
            'registration_date': _format_dt(registration.submitted_dt, tzinfo),
            'submitted_dt': _iso(registration.submitted_dt),
            'modification_date': _format_dt(registration.modified_dt, tzinfo),
            'modified_dt': _iso(registration.modified_dt),
            'checked_in': registration.checked_in,
            'checked_in_date': _format_dt(registration.checked_in_dt, tzinfo),
            'checked_in_dt': _iso(registration.checked_in_dt),
            'tags': [{'title': tag.title, 'color': tag.color} for tag in registration.tags],
            'price': format_currency(price, registration.currency),  # like render_price()
            'price_value': float(price),
            'payment_date': _format_dt(registration.payment_dt, tzinfo),
            'payment_dt': _iso(registration.payment_dt),
            'created_by': registration.created_by.full_name if registration.created_by else '',
            'visibility': registration.visibility.title,
            'consent_to_publish': registration.consent_to_publish.title,
            'participant_hidden': registration.participant_hidden,
            'receipts_count': registration.num_receipt_files,
        }

    def _get_field_columns(self):
        """The columns for the form fields, and which column each field's answers go to.

        Fields with the same internal name share a column (personal data fields always have one, e.g.
        `country`). Within an event, Indico only allows the same internal name on fields of the same type; across
        events nothing prevents e.g. a number field and a text field with the same name, so a column may mix
        both (when sorting, the page puts the numbers first and the text after).
        Fields without an internal name get a column of their own, in their form's group.

        Fields that can be filtered (choices, checkboxes, country...) also get the options of their filter.
        They are captions, not ids: choice ids are random per form, so "M" in one form and "M" in another
        only match by caption.

        :return: a list of column dicts (see `_make_column`), a {field_id: column_key} dict and
                 a {field_id: {choice_id: caption}} dict for the filterable fields
        """
        titles_by_key = {}
        options_by_key = {}  # only for filterable fields
        choices_by_field_id = {}
        regform_by_key = {}  # only for fields without an internal name, which belong to a single form
        column_by_field_id = {}
        for regform in self.regforms:
            # in the order they appear in the form: `position` only counts within a section, so `active_fields`
            # alone would mix the sections (all the 1st fields, then all the 2nd ones...)
            for field in sorted(regform.active_fields, key=lambda field: (field.parent.position, field.position)):
                if field.personal_data_type and field.personal_data_type not in PERSONAL_DATA_COLUMNS:
                    continue
                if field.internal_name:
                    key = f'field:{field.internal_name}'
                else:
                    key = f'field-id:{field.id}'
                    regform_by_key[key] = regform
                # e.g. "Diet" in one form and "Dietary requirements" in another (repeats are removed in _make_column)
                titles_by_key.setdefault(key, []).append(field.title)
                column_by_field_id[field.id] = key
                if (filter_choices := self._get_field_impl(field).filter_choices) is not None:
                    choices = {str(choice_id): str(caption) for choice_id, caption in filter_choices.items()}
                    choices_by_field_id[field.id] = choices
                    options = options_by_key.setdefault(key, [])
                    options += [caption for caption in choices.values() if caption not in options]
        columns = []
        for key, titles in titles_by_key.items():
            if key in PERSONAL_DATA_KEYS:
                group = 'personal_data'
            elif key in regform_by_key:
                group = 'form'
            else:
                group = 'custom'
            columns.append(self._make_column(key, titles, group, regform_by_key.get(key), options_by_key.get(key)))
        return columns, column_by_field_id, choices_by_field_id

    def _get_plugin_items(self, regform, registrations):
        """The columns plugins add to core's registration list of this form (`registrant_list_items` signal).

        :return: (column key, title, {registration id: text}) for each column
        """
        items = named_objects_from_signal(signals.event.registrant_list_items.send(regform))
        for name, item_cls in items.items():
            item = item_cls(regform.event, regform)
            if item.filter_only:
                continue
            cells = item.load_data(registrations)  # {registration: RegistrationListColumn}
            # the cell content may be HTML; text_value is the plain text core uses for sorting
            values = {registration.id: text for registration, cell in cells.items()
                      if (text := str(cell.text_value))}  # empty cells are left out, see get_data
            yield f'ext:{name}', str(item.title), values

    def _merge_plugin_columns(self, plugin_titles):
        """Plugin columns with the same name in several forms share a column, like fields with an internal name.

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
        """A column for React: the Columns menu shows it under its group's header (the form's title for 'form')."""
        return {
            'key': key,
            'label': ' / '.join(_unique_titles(titles)),
            'group': group,  # 'personal_data', 'custom', 'form' or 'other'
            'form_id': regform.id if regform else None,
            'form_title': regform.title if regform else None,
            'event_id': regform.event.id if regform else None,  # the category page groups these by event
            'event_title': regform.event.title if regform else None,  # form titles repeat across events
            'filter_options': filter_options,  # None if the column can't be filtered
        }

    def _sort_columns(self, columns):
        """Order the columns group by group, which is also the order of the headers in the Columns menu.

        Personal data in core's order, then the fields shared by several forms, then each form's own fields
        followed by its plugin columns, then plugin columns shared by several forms.
        """
        form_ids = [regform.id for regform in self.regforms]

        def sort_key(column):
            is_plugin = column['key'].startswith('ext:')
            if column['group'] == 'personal_data':
                return (0, PERSONAL_DATA_KEYS.index(column['key']))
            if column['group'] == 'custom':
                return (1,)  # sorted() is stable, so these keep the order of their forms
            if column['group'] == 'form':
                # plugins send their items in no particular order; sorting by label keeps "X: Type" next to
                # "X: Affiliation", while fields keep their order in the form
                return (2, form_ids.index(column['form_id']), is_plugin, column['label'].lower() if is_plugin else '')
            return (3, column['label'].lower())

        return sorted(columns, key=sort_key)

    def _get_field_impl(self, field):
        """The field's type implementation (text, choices, number...), created once per field.

        Core's `field.field_impl` creates a new one on every access (through a signal), and the answers' friendly
        values and prices use it for every answer of every registration, which adds up with thousands of them.
        """
        if (impl := self._field_impls.get(field.id)) is None:
            impl = self._field_impls[field.id] = field.field_impl
        return impl

    def _get_price(self, registration):
        """The same as core's `registration.price`, but with the cached field implementations.

        The price isn't stored: it's the base price plus the price adjustment plus the price of each answer
        (e.g. a paid choice), never below 0.
        """
        answers_price = sum(self._get_field_impl(data.field_data.field).calculate_price(data.data,
                                                                                       data.field_data.versioned_data)
                            for data in registration.data)
        # like core: through str() so a float price like 100.1 doesn't become Decimal('100.0999999...')
        answers_price = Decimal(str(answers_price))
        base_price = registration.base_price or Decimal(0)
        price_adjustment = registration.price_adjustment or Decimal(0)
        return (base_price + price_adjustment + answers_price).max(0)

    def _get_field_values(self, registration):
        """The registrant's answers, keyed like the columns, e.g. {'field:country': 'Portugal'}."""
        values = {}
        for data in registration.data:
            if not (key := self._column_by_field_id.get(data.field_data.field_id)):
                continue
            if data.field_data.field.input_type == 'number':
                # keep it a number so the column sorts 9 before 10 (as text, "10" < "9")
                if data.data is not None:
                    values[key] = data.data
                continue
            # not `data.get_friendly_data()`, which creates the field's implementation again for every answer
            value = self._get_field_impl(data.field_data.field).get_friendly_data(data, for_humans=True)
            # some fields give a lazy translation (e.g. "Yes"), which has to become plain text for React;
            # unanswered fields are left out (see get_data)
            if value is not None and (text := str(value)):
                values[key] = text
        return values

    def _get_field_choices(self, registration):
        """The captions of the options the registrant selected in filterable fields, keyed like the columns."""
        result = {}
        for data in registration.data:
            field_id = data.field_data.field_id
            if not (captions := self._choices_by_field_id.get(field_id)):
                continue
            value = data.data
            if isinstance(value, dict):
                selected = list(value)  # choice fields: {choice id: number of slots}
            elif isinstance(value, list):
                selected = [str(item) for item in value]  # sessions: session block ids
            elif isinstance(value, bool):
                selected = [str(value).lower()]  # checkboxes: 'true' or 'false', like their filter_choices
            elif value:
                selected = [str(value)]  # country code
            else:
                selected = []  # not answered
            if selected_captions := [captions[choice_id] for choice_id in selected if choice_id in captions]:
                result[self._column_by_field_id[field_id]] = selected_captions  # nothing selected: left out
        return result
