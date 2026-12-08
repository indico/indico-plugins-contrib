# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

import pytest
from marshmallow import ValidationError

from indico.modules.events.features.util import set_feature_enabled
from indico.modules.events.registration.models.form_fields import RegistrationFormField
from indico.modules.events.registration.models.items import RegistrationFormSection
from indico.modules.events.registration.models.registrations import RegistrationData
from indico.modules.events.registration.util import create_registration, make_registration_schema
from indico.modules.users.models.affiliations import Affiliation

from indico_affiliation_extras.fields import (
    REPRESENTATION_AFFILIATION_PRELOAD_LIMIT,
    RepresentationField,
    iter_representation_reglist_items,
)
from indico_affiliation_extras.focal_points import set_focal_points
from indico_affiliation_extras.models.catalogs import AffiliationCatalog
from indico_affiliation_extras.models.lists import AffiliationList, AffiliationListMode
from indico_affiliation_extras.permissions import set_focal_point_management_enabled
from indico_affiliation_extras.settings import event_settings


pytest_plugins = 'indico.modules.events.registration.testing.fixtures'


def _login(test_client, user):
    with test_client.session_transaction() as sess:
        sess.set_session_user(user)


def _create_affiliation_list(db, event, *, name='Representatives', is_enabled=True, affiliations=()):
    catalog = AffiliationCatalog(name='Catalog', event=event)
    db.session.add(catalog)
    db.session.flush()
    affiliation_list = AffiliationList(catalog=catalog, name=name, position=1, is_enabled=is_enabled)
    affiliation_list.affiliations.update(affiliations)
    db.session.add(affiliation_list)
    db.session.flush()
    event_settings.set(event, 'default_catalog_id', catalog.id)
    return affiliation_list


def _create_representation_field(db, regform, *, title='Representation'):
    field = RegistrationFormField(
        input_type=RepresentationField.name,
        title=title,
        parent=regform.sections[0],
        registration_form=regform,
    )
    field.data = {}
    field.versioned_data = {}
    db.session.add(field)
    db.session.flush()
    return field


@pytest.fixture
def representation_field(dummy_regform):
    field = RegistrationFormField(
        input_type=RepresentationField.name,
        title='Representation',
        parent=dummy_regform.sections[0],
        registration_form=dummy_regform,
    )
    field.versioned_data = {}
    return field


def test_representation_field_validates_required_representation_and_affiliation(representation_field):
    representation_field.is_required = True
    mm_field = representation_field.field_impl.create_mm_field()
    with pytest.raises(ValidationError) as exc_info:
        mm_field.deserialize({})
    assert ''.join(exc_info.value.messages) == 'This field cannot be empty.'
    with pytest.raises(ValidationError) as exc_info:
        mm_field.deserialize({'representationId': 1, 'affiliation': {'id': None, 'text': ''}})
    assert ''.join(exc_info.value.messages) == 'Please select an affiliation from the list'


def test_representation_field_rejects_custom_affiliation(representation_field):
    validator = representation_field.field_impl.get_validators(None)
    with pytest.raises(ValidationError, match='Please select an affiliation from the list'):
        validator({'representation_id': 1, 'affiliation': {'id': None, 'text': 'CERN'}})


@pytest.mark.parametrize(('management', 'manager_only'), ((False, True), (True, False)))
@pytest.mark.usefixtures('request_context')
def test_registration_uses_default_for_omitted_required_representation(db, dummy_regform, management, manager_only):
    section = RegistrationFormSection(
        registration_form=dummy_regform, title='Representation', is_manager_only=manager_only
    )
    field = _create_representation_field(db, dummy_regform)
    field.parent = section
    field.is_required = True
    db.session.flush()
    payload = {'first_name': 'Test', 'last_name': 'Registrant', 'email': 'registrant@example.test'}

    if management:
        with pytest.raises(ValidationError) as exc_info:
            make_registration_schema(dummy_regform, management=True)().load(payload)
        assert exc_info.value.messages[field.html_field_name] == ['Missing data for required field.']

    schema = make_registration_schema(dummy_regform, management=management, override_required=management)
    data = schema().load(payload)
    registration = create_registration(dummy_regform, data, management=management, notify_user=False)
    db.session.flush()

    assert registration.id is not None
    assert registration.data_by_field[field.id].data == field.field_impl.default_value


@pytest.mark.parametrize('override_required', (False, True))
@pytest.mark.parametrize(
    'empty_value',
    (
        {},
        {'representationId': None, 'representationName': '', 'affiliation': {'id': None, 'text': ''}},
    ),
)
@pytest.mark.usefixtures('request_context')
def test_manager_can_submit_empty_representation_only_with_override(db, dummy_regform, override_required, empty_value):
    field = _create_representation_field(db, dummy_regform)
    field.is_required = True
    db.session.flush()
    payload = {
        'first_name': 'Test',
        'last_name': 'Registrant',
        'email': 'registrant@example.test',
        field.html_field_name: empty_value,
    }
    schema = make_registration_schema(dummy_regform, management=True, override_required=override_required)()

    if not override_required:
        with pytest.raises(ValidationError) as exc_info:
            schema.load(payload)
        assert set(exc_info.value.messages) == {field.html_field_name}
        return

    data = schema.load(payload)
    registration = create_registration(dummy_regform, data, management=True, notify_user=False)
    db.session.flush()
    assert registration.data_by_field[field.id].data == field.field_impl.default_value


@pytest.mark.parametrize('affiliation', ({'id': None, 'text': ''}, {'id': 123, 'text': 'CERN'}))
def test_required_override_keeps_custom_representation_validation(db, dummy_regform, affiliation):
    field = _create_representation_field(db, dummy_regform)
    field.is_required = True
    affiliation_list = _create_affiliation_list(db, dummy_regform.event)
    affiliation_list.affiliation_mode = AffiliationListMode.custom
    db.session.flush()
    schema = make_registration_schema(dummy_regform, management=True, override_required=True)()

    with pytest.raises(ValidationError) as exc_info:
        schema.load({
            'first_name': 'Test',
            'last_name': 'Registrant',
            'email': 'registrant@example.test',
            field.html_field_name: {'representationId': affiliation_list.id, 'affiliation': affiliation},
        })
    assert set(exc_info.value.messages) == {field.html_field_name}


def test_representation_field_rejects_invalid_affiliation_list(db, representation_field, dummy_reg):
    with pytest.raises(ValidationError, match='Invalid representation type'):
        representation_field.field_impl.process_form_data(
            dummy_reg,
            {'representation_id': 999999, 'affiliation': {'id': None, 'text': ''}},
        )


def test_representation_field_rejects_affiliation_not_in_affiliation_list(db, representation_field, dummy_reg):
    allowed = Affiliation(name='Allowed')
    forbidden = Affiliation(name='Forbidden')
    db.session.add_all([allowed, forbidden])
    db.session.flush()
    affiliation_list = _create_affiliation_list(
        db,
        representation_field.registration_form.event,
        affiliations={allowed},
    )

    with pytest.raises(ValidationError, match='Invalid affiliation'):
        representation_field.field_impl.process_form_data(
            dummy_reg,
            {'representation_id': affiliation_list.id, 'affiliation': {'id': forbidden.id, 'text': forbidden.name}},
        )


def test_representation_field_canonicalizes_and_snapshots_value(db, representation_field, dummy_reg):
    affiliation = Affiliation(name='CERN')
    db.session.add(affiliation)
    db.session.flush()
    affiliation_list = _create_affiliation_list(
        db,
        representation_field.registration_form.event,
        name='Delegates',
        affiliations={affiliation},
    )

    rv = representation_field.field_impl.process_form_data(
        dummy_reg,
        {
            'representation_id': affiliation_list.id,
            'representation_name': '',
            'affiliation': {'id': affiliation.id, 'text': 'Wrong name'},
        },
    )

    assert rv['data'] == {
        'representation_id': affiliation_list.id,
        'representation_name': 'Delegates',
        'affiliation': {'id': affiliation.id, 'text': 'CERN'},
    }


def test_representation_field_keeps_unchanged_value_when_list_disabled(db, representation_field, dummy_reg):
    affiliation = Affiliation(name='CERN')
    db.session.add(affiliation)
    db.session.flush()
    affiliation_list = _create_affiliation_list(
        db, representation_field.registration_form.event, name='Delegates', affiliations={affiliation}
    )
    stored = {
        'representation_id': affiliation_list.id,
        'representation_name': 'Delegates',
        'affiliation': {'id': affiliation.id, 'text': 'CERN'},
    }
    old_data = RegistrationData(registration=dummy_reg, field_data=representation_field.current_data, data=stored)
    db.session.flush()
    # The list is disabled after submission; re-saving the registration (e.g. editing an
    # unrelated field) must not re-validate the unchanged value against the live config.
    affiliation_list.is_enabled = False
    db.session.flush()

    rv = representation_field.field_impl.process_form_data(dummy_reg, dict(stored), old_data=old_data)

    assert rv == {}


def test_representation_field_renders_summary_and_reglist_data(representation_field):
    registration_data = RegistrationData(
        field_data=representation_field.current_data,
        data={
            'representation_id': 1,
            'representation_name': 'Delegates',
            'affiliation': {'id': 2, 'text': 'CERN'},
        },
    )

    summary = representation_field.field_impl.render_summary_data(registration_data)
    reglist_column = representation_field.field_impl.render_reglist_column(registration_data)

    assert summary == 'Delegates - CERN'
    assert reglist_column.content == 'Delegates - CERN'
    assert reglist_column.text_value == 'Delegates - CERN'


@pytest.mark.parametrize('affiliation_id', (None, 2))
def test_representation_field_adds_split_reglist_columns(db, dummy_regform, dummy_reg, affiliation_id):
    field = _create_representation_field(db, dummy_regform)
    other_field = _create_representation_field(db, dummy_regform, title='Alternate representation')
    dummy_reg.data.append(
        RegistrationData(
            field_data=field.current_data,
            data={
                'representation_id': 1,
                'representation_name': 'Delegates',
                'affiliation': {'id': affiliation_id, 'text': 'CERN'},
            },
        )
    )
    db.session.flush()

    item_classes = {item.name: item for item in iter_representation_reglist_items(dummy_regform)}
    type_item = item_classes[f'affiliation_extras_representation_{field.id}_type'](dummy_regform.event, dummy_regform)
    affiliation_item = item_classes[f'affiliation_extras_representation_{field.id}_affiliation'](
        dummy_regform.event, dummy_regform
    )

    assert list(item_classes) == [
        f'affiliation_extras_representation_{field.id}_type',
        f'affiliation_extras_representation_{field.id}_affiliation',
        f'affiliation_extras_representation_{other_field.id}_type',
        f'affiliation_extras_representation_{other_field.id}_affiliation',
    ]
    assert type_item.title == 'Representation: Type'
    assert affiliation_item.title == 'Representation: Affiliation'
    assert type_item.load_data([dummy_reg])[dummy_reg].content == 'Delegates'
    assert affiliation_item.load_data([dummy_reg])[dummy_reg].content == 'CERN'


def test_representation_field_view_data_preloads_small_affiliation_list(db, dummy_regform):
    field = _create_representation_field(db, dummy_regform)
    affiliations = {Affiliation(name=f'Affiliation {i:02d}') for i in range(REPRESENTATION_AFFILIATION_PRELOAD_LIMIT)}
    db.session.add_all(affiliations)
    db.session.flush()
    _create_affiliation_list(db, dummy_regform.event, affiliations=affiliations)

    [representation_type] = field.view_data['representationTypes']
    assert representation_type['affiliationMode'] == 'predefined'
    assert [item['name'] for item in representation_type['affiliations']] == [
        f'Affiliation {i:02d}' for i in range(REPRESENTATION_AFFILIATION_PRELOAD_LIMIT)
    ]


def test_representation_field_view_data_does_not_preload_large_affiliation_list(db, dummy_regform):
    field = _create_representation_field(db, dummy_regform)
    affiliations = {
        Affiliation(name=f'Affiliation {i:02d}') for i in range(REPRESENTATION_AFFILIATION_PRELOAD_LIMIT + 1)
    }
    db.session.add_all(affiliations)
    db.session.flush()
    _create_affiliation_list(db, dummy_regform.event, affiliations=affiliations)

    [representation_type] = field.view_data['representationTypes']
    assert 'affiliations' not in representation_type


def test_search_keeps_server_side_search_for_non_empty_queries(test_client, db, dummy_regform):
    field = _create_representation_field(db, dummy_regform)
    allowed = Affiliation(name='CERN Allowed')
    blocked = Affiliation(name='CERN Blocked')
    db.session.add_all([allowed, blocked])
    db.session.flush()
    affiliation_list = _create_affiliation_list(db, dummy_regform.event, affiliations={allowed})

    resp = test_client.get(
        f'/event/{dummy_regform.event.id}/affiliation-extras/registration/{dummy_regform.id}/'
        f'affiliations/{field.id}/list/{affiliation_list.id}?q=CERN'
    )

    assert resp.status_code == 200
    assert [item['name'] for item in resp.json] == ['CERN Allowed']


def test_search_rejects_affiliation_list_from_other_event(test_client, db, dummy_regform, create_event):
    field = _create_representation_field(db, dummy_regform)
    other_affiliation_list = _create_affiliation_list(db, create_event())

    resp = test_client.get(
        f'/event/{dummy_regform.event.id}/affiliation-extras/registration/{dummy_regform.id}/'
        f'affiliations/{field.id}/list/{other_affiliation_list.id}?q=CERN'
    )

    assert resp.status_code == 404


def test_management_search_allows_private_regform_for_managers(test_client, db, dummy_user, dummy_regform):
    dummy_regform.private = True
    dummy_regform.event.update_principal(dummy_user, full_access=True)
    field = _create_representation_field(db, dummy_regform)
    affiliation_list = _create_affiliation_list(db, dummy_regform.event)
    _login(test_client, dummy_user)

    resp = test_client.get(
        f'/event/{dummy_regform.event.id}/manage/affiliation-extras/registration/{dummy_regform.id}/'
        f'affiliations/{field.id}/list/{affiliation_list.id}?q=test'
    )

    assert resp.status_code == 200


def test_management_search_allows_focal_points(
    test_client, db, dummy_user, dummy_regform, create_representation_field, create_event_catalog
):
    field = create_representation_field(dummy_regform)
    switzerland = Affiliation(name='Switzerland', country_code='CH')
    db.session.add(switzerland)
    affiliation_list = create_event_catalog(dummy_regform.event, [switzerland])
    set_focal_points(switzerland, {dummy_user})
    set_focal_point_management_enabled(dummy_regform, True)
    db.session.flush()
    _login(test_client, dummy_user)

    resp = test_client.get(
        f'/event/{dummy_regform.event.id}/manage/affiliation-extras/registration/{dummy_regform.id}/'
        f'affiliations/{field.id}/list/{affiliation_list.id}?q=Switz'
    )

    assert resp.status_code == 200
    assert [item['id'] for item in resp.json] == [switzerland.id]


@pytest.mark.parametrize(('permissions', 'expected_status'), ((set(), 403), ({'registration_edit'}, 200)))
def test_management_search_respects_focal_point_form_setting(
    test_client,
    db,
    dummy_user,
    dummy_regform,
    create_regform,
    create_representation_field,
    create_event_catalog,
    permissions,
    expected_status,
):
    event = dummy_regform.event
    create_representation_field(dummy_regform)
    set_focal_point_management_enabled(dummy_regform, True)
    other_form = create_regform(event)
    field = create_representation_field(other_form)
    affiliation = Affiliation(name='CERN')
    db.session.add(affiliation)
    affiliation_list = create_event_catalog(event, [affiliation])
    set_focal_points(affiliation, {dummy_user})
    if permissions:
        event.update_principal(dummy_user, permissions=permissions)
    db.session.flush()
    _login(test_client, dummy_user)

    resp = test_client.get(
        f'/event/{event.id}/manage/affiliation-extras/registration/{other_form.id}/'
        f'affiliations/{field.id}/list/{affiliation_list.id}?q=CERN'
    )

    assert resp.status_code == expected_status


@pytest.mark.parametrize('is_required', (False, True))
def test_representation_field_accepts_and_displays_custom_affiliation(db, representation_field, dummy_reg, is_required):
    affiliation_list = _create_affiliation_list(db, representation_field.registration_form.event, name='Other')
    affiliation_list.affiliation_mode = AffiliationListMode.custom
    representation_field.is_required = is_required
    value = {
        'representation_id': affiliation_list.id,
        'representation_name': 'Untrusted name',
        'affiliation': {'id': None, 'text': '  Independent organization  '},
    }

    representation_field.field_impl.get_validators(None)(value)
    result = representation_field.field_impl.process_form_data(dummy_reg, value)

    assert result['data'] == {
        'representation_id': affiliation_list.id,
        'representation_name': 'Other',
        'affiliation': {'id': None, 'text': 'Independent organization'},
    }
    stored = RegistrationData(field_data=representation_field.current_data, data=result['data'])
    assert representation_field.field_impl.render_summary_data(stored) == 'Other - Independent organization'
    assert (
        representation_field.field_impl.render_reglist_column(stored).text_value == 'Other - Independent organization'
    )


@pytest.mark.parametrize(
    'affiliation',
    (
        {'id': None, 'text': ''},
        {'id': None, 'text': '   '},
        {'id': 123, 'text': 'Predefined organization'},
    ),
)
def test_custom_representation_requires_nonempty_custom_text(db, representation_field, affiliation):
    affiliation_list = _create_affiliation_list(db, representation_field.registration_form.event)
    affiliation_list.affiliation_mode = AffiliationListMode.custom

    with pytest.raises(ValidationError, match='Please enter'):
        representation_field.field_impl.get_validators(None)({
            'representation_id': affiliation_list.id,
            'affiliation': affiliation,
        })


def test_representation_view_and_search_ignore_preserved_members_in_custom_lists(db, test_client, dummy_regform):
    field = _create_representation_field(db, dummy_regform)
    affiliation = Affiliation(name='Preserved affiliation')
    db.session.add(affiliation)
    db.session.flush()
    affiliation_list = _create_affiliation_list(db, dummy_regform.event, affiliations={affiliation})
    affiliation_list.affiliation_mode = AffiliationListMode.custom

    [representation_type] = field.view_data['representationTypes']
    assert representation_type['affiliationMode'] == 'custom'
    assert 'affiliations' not in representation_type
    response = test_client.get(
        f'/event/{dummy_regform.event.id}/affiliation-extras/registration/{dummy_regform.id}/'
        f'affiliations/{field.id}/list/{affiliation_list.id}?q=Preserved'
    )
    assert response.status_code == 200
    assert response.json == []


def test_representation_keeps_custom_value_after_mode_changes(db, dummy_regform, dummy_reg):
    field = _create_representation_field(db, dummy_regform)
    affiliation_list = _create_affiliation_list(db, dummy_regform.event)
    stored = {
        'representation_id': affiliation_list.id,
        'representation_name': 'Representatives',
        'affiliation': {'id': None, 'text': 'Independent organization'},
    }
    old_data = RegistrationData(registration=dummy_reg, field_data=field.current_data, data=stored)
    db.session.flush()

    field.field_impl.get_validators(dummy_reg)(dict(stored))
    assert field.field_impl.process_form_data(dummy_reg, dict(stored), old_data=old_data) == {}


@pytest.mark.parametrize(
    'value',
    (
        {},
        {'representationId': None},
        {'affiliation': {'id': None, 'text': ''}},
        {'representationId': None, 'representationName': '', 'affiliation': {'id': None, 'text': ''}},
    ),
)
@pytest.mark.parametrize('partial', (False, True))
def test_optional_empty_representation_is_normalized_and_displays_empty(
    representation_field, dummy_reg, value, partial
):
    impl = representation_field.field_impl
    assert impl.create_mm_field().deserialize(value, partial=partial) == {}
    result = impl.process_form_data(dummy_reg, {})
    assert result['data'] == {}
    stored = RegistrationData(field_data=representation_field.current_data, data=result['data'])
    assert impl.render_summary_data(stored) == ''
    assert impl.render_reglist_column(stored).text_value == ''


@pytest.mark.parametrize(
    ('mode', 'value', 'message'),
    (
        (AffiliationListMode.predefined, {}, 'Please select an affiliation from the list'),
        (
            AffiliationListMode.predefined,
            {'affiliation': {'text': 'Example'}},
            'Please select an affiliation from the list',
        ),
        (AffiliationListMode.custom, {}, 'Please enter an affiliation name'),
        (AffiliationListMode.custom, {'affiliation': {'id': None}}, 'Please enter an affiliation name'),
    ),
)
def test_partial_representation_validates_incomplete_affiliation(db, dummy_regform, mode, value, message):
    field = _create_representation_field(db, dummy_regform)
    affiliation_list = _create_affiliation_list(db, dummy_regform.event)
    affiliation_list.affiliation_mode = mode
    value = {'representationId': affiliation_list.id, **value}

    with pytest.raises(ValidationError) as exc_info:
        field.field_impl.create_mm_field().deserialize(value, partial=True)
    assert ''.join(exc_info.value.messages) == message


def test_partial_representation_rejects_affiliation_without_type(representation_field):
    with pytest.raises(ValidationError) as exc_info:
        representation_field.field_impl.create_mm_field().deserialize(
            {'affiliation': {'id': None, 'text': 'Example'}}, partial=True
        )
    assert ''.join(exc_info.value.messages) == 'Please select a representation type'


def test_representation_rejects_affiliation_without_type(representation_field):
    with pytest.raises(ValidationError, match='Please select a representation type'):
        representation_field.field_impl.get_validators(None)({
            'representation_id': None,
            'affiliation': {'id': None, 'text': 'Independent organization'},
        })


class TestRepresentationCatalog:
    @pytest.mark.usefixtures('no_csrf_check')
    @pytest.mark.parametrize(
        ('previous', 'selected', 'expected_log'),
        (
            (
                None,
                'Selected catalog',
                {'Previous catalog': 'Default catalog (event default)', 'Catalog': 'Selected catalog'},
            ),
            (
                'Selected catalog',
                None,
                {'Previous catalog': 'Selected catalog', 'Catalog': 'Default catalog (event default)'},
            ),
            (
                'Selected catalog',
                'Alternative catalog',
                {'Previous catalog': 'Selected catalog', 'Catalog': 'Alternative catalog'},
            ),
        ),
    )
    def test_setting_selection_is_saved_and_logged(
        self,
        test_client,
        db,
        dummy_user,
        dummy_regform,
        create_event_catalog,
        create_representation_field,
        previous,
        selected,
        expected_log,
    ):
        dummy_regform.event.update_principal(dummy_user, full_access=True)
        set_feature_enabled(dummy_regform.event, 'registration', True)
        _login(test_client, dummy_user)
        catalog_ids = {None: None}
        for name in ('Default catalog', 'Selected catalog', 'Alternative catalog'):
            catalog = create_event_catalog(dummy_regform.event, []).catalog
            catalog.name = name
            catalog_ids[name] = catalog.id
        event_settings.set(dummy_regform.event, 'default_catalog_id', catalog_ids['Default catalog'])
        field = create_representation_field(dummy_regform)
        field.data = {'catalog_id': catalog_ids[previous]}
        db.session.flush()
        url = (
            f'/event/{dummy_regform.event.id}/manage/registration/{dummy_regform.id}/'
            f'form/sections/{field.parent_id}/fields/{field.id}'
        )

        response = test_client.patch(
            url, json={'fieldData': {'title': field.title, 'catalogId': catalog_ids[selected]}}
        )

        assert response.status_code == 200
        assert field.data['catalog_id'] == catalog_ids[selected]
        summary = f'Representation catalog for field "{field.title}" in "{dummy_regform.title}" changed'
        log = dummy_regform.event.log_entries.filter_by(summary=summary).one()
        assert log.module == 'Registration'
        assert {key: log.data[key] for key in ('Previous catalog', 'Catalog')} == expected_log

    @pytest.mark.usefixtures('no_csrf_check')
    def test_unchanged_catalog_selection_is_not_logged(
        self, test_client, db, dummy_user, dummy_regform, create_event_catalog, create_representation_field
    ):
        dummy_regform.event.update_principal(dummy_user, full_access=True)
        set_feature_enabled(dummy_regform.event, 'registration', True)
        _login(test_client, dummy_user)
        selected = create_event_catalog(dummy_regform.event, []).catalog
        field = create_representation_field(dummy_regform)
        field.data = {'catalog_id': selected.id}
        db.session.flush()
        url = (
            f'/event/{dummy_regform.event.id}/manage/registration/{dummy_regform.id}/'
            f'form/sections/{field.parent_id}/fields/{field.id}'
        )

        response = test_client.patch(url, json={'fieldData': {'title': field.title, 'catalogId': selected.id}})

        assert response.status_code == 200
        summary = f'Representation catalog for field "{field.title}" in "{dummy_regform.title}" changed'
        assert not dummy_regform.event.log_entries.filter_by(summary=summary).has_rows()

    def test_field_uses_explicit_catalog(self, db, dummy_regform, create_event_catalog, create_representation_field):
        selected = create_event_catalog(dummy_regform.event, [])
        field = create_representation_field(dummy_regform)
        field.data = {'catalog_id': selected.catalog_id}
        create_event_catalog(dummy_regform.event, [])

        assert [item['id'] for item in field.view_data['representationTypes']] == [selected.id]

    @pytest.mark.parametrize('unavailable', ('deleted', 'unrelated', 'missing'))
    def test_unavailable_override_does_not_fall_back(
        self, db, dummy_regform, create_event, create_event_catalog, create_representation_field, unavailable
    ):
        create_event_catalog(dummy_regform.event, [])
        selected = create_event_catalog(create_event() if unavailable == 'unrelated' else dummy_regform.event, [])
        field = create_representation_field(dummy_regform)
        field.data = {'catalog_id': selected.catalog_id if unavailable != 'missing' else 999999}
        selected.catalog.is_deleted = unavailable == 'deleted'

        assert field.view_data['representationTypes'] == []

    @pytest.mark.parametrize('inherited', (False, True))
    def test_setup_accepts_available_catalog(
        self, dummy_regform, db, create_event_catalog, create_representation_field, inherited
    ):
        selected = create_event_catalog(dummy_regform.event, [])
        if inherited:
            selected.catalog.event = None
            selected.catalog.category = dummy_regform.event.category
            db.session.flush()
        field = create_representation_field(dummy_regform)
        schema = field.field_impl.create_setup_schema(context={'regform': dummy_regform, 'field': field})

        assert schema.load({'catalog_id': selected.catalog_id}) == {'catalog_id': selected.catalog_id}

    def test_setup_rejects_unrelated_catalog(
        self, dummy_regform, create_event, create_event_catalog, create_representation_field
    ):
        selected = create_event_catalog(create_event(), [])
        field = create_representation_field(dummy_regform)
        schema = field.field_impl.create_setup_schema(context={'regform': dummy_regform, 'field': field})

        with pytest.raises(ValidationError, match='unavailable for this event'):
            schema.load({'catalog_id': selected.catalog_id})

    @pytest.mark.parametrize('use_selected', (False, True))
    def test_submission_validates_against_field_catalog(
        self, db, dummy_regform, dummy_reg, create_event_catalog, create_representation_field, use_selected
    ):
        affiliation = Affiliation(name='CERN')
        db.session.add(affiliation)
        selected = create_event_catalog(dummy_regform.event, [affiliation])
        default = create_event_catalog(dummy_regform.event, [affiliation])
        field = create_representation_field(dummy_regform)
        field.data = {'catalog_id': selected.catalog_id}
        value = {
            'representation_id': selected.id if use_selected else default.id,
            'representation_name': '',
            'affiliation': {'id': affiliation.id, 'text': affiliation.name},
        }

        if use_selected:
            result = field.field_impl.process_form_data(dummy_reg, value)
            assert result['data']['representation_id'] == selected.id
        else:
            with pytest.raises(ValidationError, match='Invalid representation type'):
                field.field_impl.process_form_data(dummy_reg, value)

    @pytest.mark.parametrize('management', (False, True))
    def test_search_is_scoped_to_field_catalog(
        self, test_client, db, dummy_user, dummy_regform, create_event_catalog, create_representation_field, management
    ):
        affiliation = Affiliation(name='CERN')
        db.session.add(affiliation)
        selected = create_event_catalog(dummy_regform.event, [affiliation])
        default = create_event_catalog(dummy_regform.event, [affiliation])
        field = create_representation_field(dummy_regform)
        field.data = {'catalog_id': selected.catalog_id}
        if management:
            dummy_regform.event.update_principal(dummy_user, full_access=True)
            _login(test_client, dummy_user)
        prefix = 'manage/' if management else ''
        url = (
            f'/event/{dummy_regform.event.id}/{prefix}affiliation-extras/registration/{dummy_regform.id}/'
            f'affiliations/{field.id}/list/'
        )

        response = test_client.get(f'{url}{selected.id}?q=CERN')
        assert response.status_code == 200
        assert [item['id'] for item in response.json] == [affiliation.id]
        assert test_client.get(f'{url}{default.id}?q=CERN').status_code == 404


@pytest.mark.parametrize('custom', (False, True))
def test_explicit_catalog_affiliation_mode_is_used_for_validation(
    db, dummy_regform, dummy_reg, create_event_catalog, create_representation_field, custom
):
    affiliation = Affiliation(name='Predefined organization')
    db.session.add(affiliation)
    selected = create_event_catalog(dummy_regform.event, [affiliation])
    selected.affiliation_mode = AffiliationListMode.custom if custom else AffiliationListMode.predefined
    create_event_catalog(dummy_regform.event, [])
    field = create_representation_field(dummy_regform)
    field.data = {'catalog_id': selected.catalog_id}
    value = {
        'representation_id': selected.id,
        'representation_name': '',
        'affiliation': {'id': None, 'text': 'Independent organization'},
    }

    if custom:
        field.field_impl.get_validators(dummy_reg)(value)
        result = field.field_impl.process_form_data(dummy_reg, value)
        assert result['data']['affiliation'] == {'id': None, 'text': 'Independent organization'}
        [representation_type] = field.view_data['representationTypes']
        assert representation_type['affiliationMode'] == 'custom'
        assert 'affiliations' not in representation_type
    else:
        with pytest.raises(ValidationError, match='Please select an affiliation from the list'):
            field.field_impl.get_validators(dummy_reg)(value)
