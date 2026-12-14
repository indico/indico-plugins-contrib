# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from decimal import Decimal
from types import SimpleNamespace

import pytest
from speaklater import make_lazy_string

from indico.core import signals
from indico.modules.events.registration.custom import CustomRegistrationListItem, RegistrationListColumn
from indico.modules.events.registration.models.items import RegistrationFormSection
from indico.modules.events.registration.models.registrations import Registration, RegistrationState
from indico.util.date_time import format_currency

from indico_registration_list_aggregator.lists import AllRegistrationsList, _unique_titles


pytestmark = pytest.mark.usefixtures('request_context')


def _choice(field, caption):
    return {next(choice_id for choice_id, text in field.data['captions'].items() if text == caption): 1}


@pytest.fixture
def two_forms(dummy_event, create_regform, create_field, create_reg, create_tag):
    """Two forms of one event, with fields partly sharing internal names, and four registrations."""
    form_a = create_regform(dummy_event, title='Registration')
    form_b = create_regform(dummy_event, title='Workshop')

    def shirt(regform, choices):
        return create_field(
            regform,
            'T-shirt',
            'single_choice',
            internal_name='t-shirt',
            item_type='dropdown',
            choices=[
                {'id': f'new:{caption}', 'caption': caption, 'is_enabled': True, 'price': price}
                for caption, price in choices
            ],
        )

    ns = SimpleNamespace(
        form_a=form_a,
        form_b=form_b,
        diet_a=create_field(form_a, 'Diet', internal_name='diet'),
        diet_b=create_field(form_b, 'diet ', internal_name='diet'),
        shirt_a=shirt(form_a, [('S', 5), ('M', 0)]),
        shirt_b=shirt(form_b, [('S', 0), ('L', 0)]),
        room_a=create_field(form_a, 'Accommodation'),
        room_b=create_field(form_b, 'Accommodation'),
        vip=create_tag(dummy_event, 'VIP'),
    )
    ns.alice = create_reg(
        form_a,
        'Alice',
        checked_in=True,
        tags={ns.vip},
        base_price=Decimal('10.50'),
        price_adjustment=Decimal(-1),
        answers={ns.diet_a: 'Vegan', ns.shirt_a: _choice(ns.shirt_a, 'S'), ns.room_a: 'Hotel'},
    )
    ns.bob = create_reg(form_a, 'Bob', state=RegistrationState.pending, answers={ns.shirt_a: _choice(ns.shirt_a, 'M')})
    ns.carol = create_reg(form_b, 'Carol', answers={ns.diet_b: 'None', ns.shirt_b: _choice(ns.shirt_b, 'S')})
    ns.dave = create_reg(
        form_b, 'Dave', state=RegistrationState.rejected, answers={ns.shirt_b: _choice(ns.shirt_b, 'L')}
    )
    return ns


def _rows(events, user, filters=None, search='', sort='friendly_id', descending=False, page=1, per_page=50, columns=()):
    return AllRegistrationsList(events, user).get_rows(
        filters or {}, search, sort, descending, page, per_page, columns
    )


def _names(data):
    return [row['full_name'].split()[0] for row in data['registrations']]


@pytest.mark.parametrize(
    ('titles', 'expected'),
    (
        (['Diet', 'diet ', ' DIET'], ['Diet']),
        (['Diet', 'Dietary requirements', 'diet'], ['Diet', 'Dietary requirements']),
    ),
)
def test_unique_titles(titles, expected):
    assert _unique_titles(titles) == expected


def test_columns(two_forms, dummy_event, dummy_user):
    columns = {
        column['key']: column
        for column in AllRegistrationsList([dummy_event], dummy_user).get_columns()['dynamic_columns']
    }
    diet = columns['field:diet']
    assert (diet['label'], diet['group'], diet['form_id']) == ('Diet', 'custom', None)
    assert sorted(columns['field:t-shirt']['filter_options']) == ['L', 'M', 'S']
    rooms = {
        (column['label'], column['group'], column['form_title'])
        for key, column in columns.items()
        if key.startswith('field-id:')
    }
    assert rooms == {('Accommodation', 'form', 'Registration'), ('Accommodation', 'form', 'Workshop')}
    personal_data = [key for key, column in columns.items() if column['group'] == 'personal_data']
    assert personal_data[:3] == ['field:title', 'field:first-name', 'field:last-name']
    assert 'field:email' not in columns


def test_columns_follow_the_sections_order(dummy_event, dummy_user, create_regform, create_field, db):
    regform = create_regform(dummy_event)
    workshop = RegistrationFormSection(registration_form=regform, title='Workshop')
    travel = RegistrationFormSection(registration_form=regform, title='Travel')
    db.session.flush()
    for section, titles in ((workshop, ['Workshop choice', 'Level']), (travel, ['Arrival', 'Departure'])):
        for title in titles:
            create_field(regform, title, section=section)
    columns = AllRegistrationsList([dummy_event], dummy_user).get_columns()['dynamic_columns']
    labels = [column['label'] for column in columns if column['group'] == 'form']
    assert labels == ['Workshop choice', 'Level', 'Arrival', 'Departure']


def test_filter_options(two_forms, dummy_event, dummy_user):
    options = AllRegistrationsList([dummy_event], dummy_user).get_columns()['filter_options']
    assert [option['value'] for option in options['events']] == [str(dummy_event.id)]
    assert [option['form_title'] for option in options['forms']] == ['Registration', 'Workshop']
    assert {option['value'] for option in options['states']} == {'complete', 'pending', 'rejected'}
    assert [option['value'] for option in options['tags']] == ['VIP']


def test_row_values(two_forms, dummy_event, dummy_user):
    columns = ('field:diet', f'field-id:{two_forms.room_a.id}')
    rows = {row['full_name']: row for row in _rows([dummy_event], dummy_user, columns=columns)['registrations']}
    alice = rows['Alice Test']
    assert alice['field:diet'] == 'Vegan'
    assert 'field:t-shirt' not in alice
    assert alice[f'field-id:{two_forms.room_a.id}'] == 'Hotel'
    assert (alice['form_title'], alice['state_name'], alice['checked_in']) == ('Registration', 'complete', True)
    assert alice['tags'] == [{'title': 'VIP', 'color': 'red'}]
    assert alice['registration_date'] == two_forms.alice.submitted_dt.isoformat()
    assert alice['timezone'] == 'UTC'
    assert rows['Bob Test']['checked_in_date'] is None
    assert 'field:diet' not in rows['Bob Test']


def test_price(two_forms, dummy_event, dummy_user):
    rows = {row['full_name']: row for row in _rows([dummy_event], dummy_user)['registrations']}
    assert two_forms.alice.price == Decimal('14.50')
    assert rows['Alice Test']['price'] == format_currency(Decimal('14.50'), 'USD')
    assert rows['Bob Test']['price'] == format_currency(Decimal(0), 'USD')


ALL = {'Alice', 'Bob', 'Carol', 'Dave'}


@pytest.mark.parametrize(
    ('make_filters', 'search', 'expected'),
    (
        pytest.param(lambda ns: {'form': [str(ns.form_a.id)]}, '', {'Alice', 'Bob'}, id='form'),
        pytest.param(lambda ns: {'state': ['pending']}, '', {'Bob'}, id='state'),
        pytest.param(lambda ns: {'state': ['pending', 'rejected']}, '', {'Bob', 'Dave'}, id='state-any-of-two'),
        pytest.param(lambda ns: {'checked_in': ['yes']}, '', {'Alice'}, id='checked-in'),
        pytest.param(lambda ns: {'checked_in': ['no']}, '', {'Bob', 'Carol', 'Dave'}, id='not-checked-in'),
        pytest.param(lambda ns: {'checked_in': ['yes', 'no']}, '', ALL, id='checked-in-both'),
        pytest.param(lambda ns: {'tags_present': ['VIP']}, '', {'Alice'}, id='has-tag'),
        pytest.param(lambda ns: {'tags_absent': ['VIP']}, '', {'Bob', 'Carol', 'Dave'}, id='does-not-have-tag'),
        pytest.param(lambda ns: {'receipts': ['yes']}, '', set(), id='has-documents'),
        pytest.param(lambda ns: {'field:t-shirt': ['S']}, '', {'Alice', 'Carol'}, id='field-caption-across-forms'),
        pytest.param(lambda ns: {'field:t-shirt': ['M', 'L']}, '', {'Bob', 'Dave'}, id='field-any-of-two'),
        pytest.param(lambda ns: {'field:t-shirt': ['XXL']}, '', set(), id='field-unknown-caption'),
        pytest.param(
            lambda ns: {'state': ['nonsense'], 'form': ['x', '²'], 'event': ['²']}, '', ALL, id='unknown-values-ignored'
        ),
        pytest.param(lambda ns: {}, 'car', {'Carol'}, id='search-name'),
        pytest.param(lambda ns: {}, 'CAROL TEST', {'Carol'}, id='search-full-name-any-case'),
        pytest.param(lambda ns: {}, '#4', {'Dave'}, id='search-id'),
        pytest.param(lambda ns: {}, '50%', set(), id='search-like-wildcards'),
        pytest.param(lambda ns: {'form': [str(ns.form_a.id)]}, '#4', set(), id='filter-and-search'),
    ),
)
def test_filters(two_forms, dummy_event, dummy_user, make_filters, search, expected):
    data = _rows([dummy_event], dummy_user, make_filters(two_forms), search)
    assert set(_names(data)) == expected
    assert data['total'] == len(expected)


@pytest.mark.parametrize(
    ('sort', 'descending', 'expected'),
    (
        ('full_name', False, ['Alice', 'Bob', 'Carol', 'Dave']),
        ('full_name', True, ['Dave', 'Carol', 'Bob', 'Alice']),
        ('friendly_id', True, ['Dave', 'Carol', 'Bob', 'Alice']),
        ('state', False, ['Alice', 'Carol', 'Bob', 'Dave']),
        ('form_title', True, ['Carol', 'Dave', 'Alice', 'Bob']),
        ('checked_in', True, ['Alice', 'Bob', 'Carol', 'Dave']),
        ('price', True, ['Dave', 'Carol', 'Bob', 'Alice']),
    ),
)
def test_sort(two_forms, dummy_event, dummy_user, sort, descending, expected):
    assert _names(_rows([dummy_event], dummy_user, sort=sort, descending=descending)) == expected


def test_pages(two_forms, dummy_event, dummy_user):
    pages = [_rows([dummy_event], dummy_user, sort='full_name', page=page, per_page=3) for page in (1, 2, 3)]
    assert [_names(page) for page in pages] == [['Alice', 'Bob', 'Carol'], ['Dave'], []]
    assert {page['total'] for page in pages} == {4}


def test_selection(two_forms, dummy_event, dummy_user):
    selection = AllRegistrationsList([dummy_event], dummy_user).get_selection({'field:t-shirt': ['S']}, '')
    assert {row['id'] for row in selection} == {two_forms.alice.id, two_forms.carol.id}
    assert set(selection[0]) == {'id', 'event_id', 'state_name', 'checked_in', 'moderation_enabled'}


def test_filter_registration_list_signal(two_forms, dummy_event, dummy_user):

    def _hide_bob(regform, user, **kwargs):
        if regform == two_forms.form_a:
            return Registration.first_name != 'Bob'

    with signals.event.filter_registration_list.connected_to(_hide_bob):
        registrations_list = AllRegistrationsList([dummy_event], dummy_user)
        assert set(_names(registrations_list.get_rows({}, '', 'friendly_id', False, 1, 50))) == {
            'Alice',
            'Carol',
            'Dave',
        }
        assert {row['id'] for row in registrations_list.get_selection({}, '')} == {
            two_forms.alice.id,
            two_forms.carol.id,
            two_forms.dave.id,
        }
        states = registrations_list.get_columns()['filter_options']['states']
        assert {option['value'] for option in states} == {'complete', 'rejected'}


class _TestColumn(CustomRegistrationListItem):
    name = 'test_col'
    title = make_lazy_string(lambda: 'Test Column')

    def load_data(self, registrations):
        return {
            reg: RegistrationListColumn(content=f'<b>{reg.first_name}</b>', text_value=reg.first_name)
            for reg in registrations
        }


class _TestFilter(CustomRegistrationListItem):
    name = 'test_filter'
    title = make_lazy_string(lambda: 'Only a filter')
    filter_only = True


def test_plugin_columns(two_forms, dummy_event, dummy_user):
    def _items(sender, **kwargs):
        yield _TestColumn
        yield _TestFilter

    with signals.event.registrant_list_items.connected_to(_items):
        registrations_list = AllRegistrationsList([dummy_event], dummy_user)
        columns = {column['key']: column for column in registrations_list.get_columns()['dynamic_columns']}
        rows = registrations_list.get_rows({}, '', 'full_name', False, 1, 50, ['ext:test_col'])['registrations']
    assert (columns['ext:test_col']['label'], columns['ext:test_col']['group']) == ('Test Column', 'other')
    assert 'ext:test_filter' not in columns
    assert [row['ext:test_col'] for row in rows] == ['Alice', 'Bob', 'Carol', 'Dave']


def test_deleted_registrations_and_forms(two_forms, dummy_event, dummy_user, db):
    two_forms.bob.is_deleted = True
    two_forms.form_b.is_deleted = True
    db.session.flush()
    registrations_list = AllRegistrationsList([dummy_event], dummy_user)
    assert _names(registrations_list.get_rows({}, '', 'friendly_id', False, 1, 50)) == ['Alice']
    columns_data = registrations_list.get_columns()
    assert [option['form_title'] for option in columns_data['filter_options']['forms']] == ['Registration']
    assert not any(column['form_title'] == 'Workshop' for column in columns_data['dynamic_columns'])


def test_several_events(dummy_event, create_event, create_regform, create_reg, dummy_user):
    other_event = create_event(title='Other')
    create_reg(create_regform(dummy_event), 'Alice')
    create_reg(create_regform(other_event), 'Zoe')
    data = _rows([dummy_event, other_event], dummy_user, sort='event_title')
    assert [(row['full_name'], row['event_title']) for row in data['registrations']] == [
        ('Alice Test', 'dummy#0'),
        ('Zoe Test', 'Other'),
    ]


def test_duplicate_choice_captions(dummy_event, create_regform, create_field, create_reg, dummy_user):
    def menu(regform, captions):
        return create_field(
            regform,
            'Menu',
            'single_choice',
            internal_name='menu',
            item_type='dropdown',
            choices=[
                {'id': f'new:{i}', 'caption': caption, 'is_enabled': True, 'price': 0}
                for i, caption in enumerate(captions)
            ],
        )

    form_a = create_regform(dummy_event, title='Summer School')
    form_b = create_regform(dummy_event, title='Workshop')
    menu_a = menu(form_a, ['Vegan', 'Vegan', 'Meat'])
    menu_b = menu(form_b, ['Vegan', 'Fish'])
    vegan_a1, vegan_a2 = [choice_id for choice_id, caption in menu_a.data['captions'].items() if caption == 'Vegan']
    create_reg(form_a, 'Alice', answers={menu_a: {vegan_a1: 1}})
    create_reg(form_a, 'Bob', answers={menu_a: {vegan_a2: 1}})
    create_reg(form_a, 'Carol', answers={menu_a: _choice(menu_a, 'Meat')})
    create_reg(form_b, 'Dave', answers={menu_b: _choice(menu_b, 'Vegan')})
    create_reg(form_b, 'Eve', answers={menu_b: _choice(menu_b, 'Fish')})

    columns = {
        column['key']: column
        for column in AllRegistrationsList([dummy_event], dummy_user).get_columns()['dynamic_columns']
    }
    assert sorted(columns['field:menu']['filter_options']) == ['Fish', 'Meat', 'Vegan']
    assert sorted(_names(_rows([dummy_event], dummy_user, {'field:menu': ['Vegan']}))) == ['Alice', 'Bob', 'Dave']
