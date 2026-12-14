# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from functools import partial

import pytest

from indico.modules.events.models.events import EventType
from indico.modules.events.registration.models.items import PersonalDataType
from indico.modules.events.registration.models.registrations import RegistrationState


EVENT_URLS = (
    '/event/{id}/manage/registration/all-registrations/',
    '/event/{id}/manage/registration/api/all-registrations',
    '/event/{id}/manage/registration/api/all-registrations/columns',
    '/event/{id}/manage/registration/api/all-registrations/selection',
)
CATEGORY_URLS = (
    '/category/{id}/manage/registrations/',
    '/category/{id}/manage/api/registrations',
    '/category/{id}/manage/api/registrations/columns',
    '/category/{id}/manage/api/registrations/selection',
)
CHECK_IN_URL = '/event/{id}/manage/registration/api/all-registrations/check-in'
MODERATE_URLS = {
    'event': '/event/{id}/manage/registration/api/all-registrations/moderate',
    'category': '/category/{id}/manage/api/registrations/moderate',
}


@pytest.fixture
def create_event(create_event):
    """Create conferences, which have the registration feature enabled by default."""
    return partial(create_event, type_=EventType.conference)


@pytest.fixture
def login(test_client):
    """Return a callable that logs a user in for the next requests."""

    def _login(user):
        with test_client.session_transaction() as sess:
            sess.set_session_user(user)

    return _login


@pytest.mark.parametrize(
    ('permission', 'status'),
    (
        (None, 403),
        ('registration', 200),
        ('full', 200),
        ('registration_moderation', 200),
        ('registration_checkin', 200),
        ('registration_edit', 200),
    ),
)
@pytest.mark.parametrize('url', EVENT_URLS)
def test_event_access(dummy_event, create_user, login, test_client, permission, status, url):
    user = create_user(420)
    if permission == 'full':
        dummy_event.update_principal(user, full_access=True)
    elif permission:
        dummy_event.update_principal(user, permissions={permission})
    login(user)
    assert test_client.get(url.format(id=dummy_event.id)).status_code == status


@pytest.mark.parametrize('url', EVENT_URLS)
def test_event_feature_disabled(create_event, dummy_user, login, test_client, url):
    event = create_event(type_=EventType.meeting)
    event.update_principal(dummy_user, full_access=True)
    login(dummy_user)
    assert test_client.get(url.format(id=event.id)).status_code == 404


@pytest.mark.parametrize(
    ('manager', 'status'),
    (
        (None, 403),
        ('event', 403),
        ('category', 200),
    ),
)
@pytest.mark.parametrize('url', CATEGORY_URLS)
def test_category_access(dummy_category, dummy_event, create_user, login, test_client, manager, status, url):
    user = create_user(420)
    if manager == 'category':
        dummy_category.update_principal(user, full_access=True)
    elif manager == 'event':
        dummy_event.update_principal(user, full_access=True)
    login(user)
    assert test_client.get(url.format(id=dummy_category.id)).status_code == status


def test_category_includes_subcategories(
    dummy_category, create_category, create_event, create_regform, create_reg, create_user, login, test_client, db
):
    manager = create_user(420)
    dummy_category.update_principal(manager, full_access=True)
    subcategory = create_category(parent=dummy_category)
    other_category = create_category()
    create_reg(create_regform(create_event(title='Here', category=dummy_category)), 'Alice')
    create_reg(create_regform(create_event(title='In a subcategory', category=subcategory)), 'Bob')
    create_reg(create_regform(create_event(title='Elsewhere', category=other_category)), 'Carol')
    deleted_event = create_event(title='Deleted', category=dummy_category)
    create_reg(create_regform(deleted_event), 'Dave')
    deleted_event.is_deleted = True
    meeting = create_event(title='No feature', category=dummy_category, type_=EventType.meeting)
    create_reg(create_regform(meeting), 'Eve')
    db.session.flush()
    login(manager)
    url = f'/category/{dummy_category.id}/manage/api/registrations'
    rows = test_client.get(url, query_string={'sort': 'full_name'}).json['registrations']
    assert [(row['full_name'], row['event_title']) for row in rows] == [
        ('Alice Test', 'Here'),
        ('Bob Test', 'In a subcategory'),
    ]
    events = test_client.get(url + '/columns').json['filter_options']['events']
    assert {event['text'] for event in events} == {'Here', 'In a subcategory'}


def test_data_args(dummy_event, create_regform, create_reg, dummy_user, login, test_client):
    dummy_event.update_principal(dummy_user, full_access=True)
    regform = create_regform(dummy_event)
    first_name = regform.get_personal_data_field(PersonalDataType.first_name)
    for name in ('Alice', 'Bob', 'Carol'):
        create_reg(regform, name, answers={first_name: name})
    login(dummy_user)
    url = f'/event/{dummy_event.id}/manage/registration/api/all-registrations'
    resp = test_client.get(
        url,
        query_string=[
            ('filter', f'form={regform.id}'),
            ('q', 'o'),
            ('sort', 'full_name'),
            ('direction', 'desc'),
            ('per_page', '25'),
            ('column', 'field:first-name'),
        ],
    )
    assert [row['full_name'] for row in resp.json['registrations']] == ['Carol Test', 'Bob Test']
    assert [row.get('field:first-name') for row in resp.json['registrations']] == ['Carol', 'Bob']
    assert resp.json['total'] == 2
    resp = test_client.get(url + '/selection', query_string={'q': 'Alice'})
    assert [row['id'] for row in resp.json] == [regform.registrations[0].id]
    for args in ({'per_page': '7'}, {'page': '0'}, {'direction': 'up'}):
        assert test_client.get(url, query_string=args).status_code == 422


def test_pages_render(dummy_event, dummy_category, dummy_user, login, test_client):
    dummy_event.update_principal(dummy_user, full_access=True)
    dummy_category.update_principal(dummy_user, full_access=True)
    login(dummy_user)
    page = test_client.get(f'/event/{dummy_event.id}/manage/registration/all-registrations/').text
    assert 'setupAllRegistrations' in page
    assert '"locked":false' in page
    for url in (
        'api/all-registrations"',
        'api/all-registrations/columns"',
        'api/all-registrations/selection"',
        'api/all-registrations/moderate"',
    ):
        assert f'/event/{dummy_event.id}/manage/registration/{url}' in page
    dummy_event.is_locked = True
    assert '"locked":true' in test_client.get(f'/event/{dummy_event.id}/manage/registration/all-registrations/').text
    page = test_client.get(f'/category/{dummy_category.id}/manage/registrations/').text
    assert '"multiEvent":true' in page
    for url in ('registrations"', 'registrations/columns"', 'registrations/selection"', 'registrations/moderate"'):
        assert f'/category/{dummy_category.id}/manage/api/{url}' in page


def test_category_breadcrumbs(dummy_category, create_category, dummy_user, login, test_client):
    subcategory = create_category(title='Sub', parent=dummy_category)
    dummy_category.update_principal(dummy_user, full_access=True)
    login(dummy_user)
    page = test_client.get(f'/category/{subcategory.id}/manage/registrations/').text
    assert f'href="/category/{dummy_category.id}/manage/registrations/"' in page


@pytest.mark.usefixtures('no_csrf_check')
@pytest.mark.parametrize(
    ('permission', 'status'),
    (
        (None, 403),
        ('registration', 200),
        ('registration_checkin', 200),
        ('registration_moderation', 403),
    ),
)
def test_check_in_access(dummy_event, create_user, login, test_client, permission, status):
    user = create_user(420)
    if permission:
        dummy_event.update_principal(user, permissions={permission})
    login(user)
    url = CHECK_IN_URL.format(id=dummy_event.id)
    assert test_client.post(url, json={'registration_ids': [], 'checked_in': True}).status_code == status


@pytest.mark.usefixtures('no_csrf_check')
def test_check_in(dummy_event, create_event, create_regform, create_reg, dummy_user, login, test_client):
    dummy_event.update_principal(dummy_user, full_access=True)
    regform = create_regform(dummy_event)
    registrations = (
        create_reg(regform, 'Alice'),
        create_reg(regform, 'Bob', state=RegistrationState.unpaid),
        create_reg(regform, 'Carol', state=RegistrationState.pending),
        create_reg(regform, 'Dave', state=RegistrationState.withdrawn),
        create_reg(create_regform(dummy_event, title='Other form'), 'Eve'),
        create_reg(create_regform(create_event()), 'Frank'),
    )
    ids = [registration.id for registration in registrations]
    login(dummy_user)
    url = CHECK_IN_URL.format(id=dummy_event.id)

    resp = test_client.post(url, json={'registration_ids': ids, 'checked_in': True})
    assert resp.json == {'changed': 3, 'skipped': 2}
    assert [registration.checked_in for registration in registrations] == [True, True, False, False, True, False]
    assert registrations[0].checked_in_dt is not None
    summaries = [entry.summary for entry in dummy_event.log_entries]
    assert sorted(summary for summary in summaries if summary.endswith('checked in')) == [
        '"Alice Test" has been checked in',
        '"Bob Test" has been checked in',
        '"Eve Test" has been checked in',
    ]

    assert test_client.post(url, json={'registration_ids': ids, 'checked_in': False}).status_code == 200
    assert not any(registration.checked_in for registration in registrations)
    assert registrations[0].checked_in_dt is None

    assert test_client.post(url, json={'registration_ids': ids}).status_code == 422
    assert test_client.get(url).status_code == 405


@pytest.mark.usefixtures('no_csrf_check')
@pytest.mark.parametrize(
    ('permission', 'status'),
    (
        (None, 403),
        ('registration', 200),
        ('registration_moderation', 200),
        ('registration_checkin', 403),
    ),
)
def test_moderate_event_access(dummy_event, create_user, login, test_client, permission, status):
    user = create_user(420)
    if permission:
        dummy_event.update_principal(user, permissions={permission})
    login(user)
    url = MODERATE_URLS['event'].format(id=dummy_event.id)
    assert test_client.post(url, json={'registration_ids': [], 'action': 'approve'}).status_code == status


@pytest.mark.usefixtures('no_csrf_check')
@pytest.mark.parametrize(('manager', 'status'), ((None, 403), ('event', 403), ('category', 200)))
def test_moderate_category_access(dummy_category, dummy_event, create_user, login, test_client, manager, status):
    user = create_user(420)
    if manager == 'category':
        dummy_category.update_principal(user, full_access=True)
    elif manager == 'event':
        dummy_event.update_principal(user, full_access=True)
    login(user)
    url = MODERATE_URLS['category'].format(id=dummy_category.id)
    assert test_client.post(url, json={'registration_ids': [], 'action': 'approve'}).status_code == status


@pytest.mark.usefixtures('no_csrf_check')
def test_moderate_approve_reject(
    dummy_event, create_event, create_regform, create_reg, dummy_user, login, test_client, mocker
):
    notify = mocker.patch('indico_registration_list_aggregator.controllers.notify_registration_state_update')
    dummy_event.update_principal(dummy_user, full_access=True)
    regform = create_regform(dummy_event)
    regform.moderation_enabled = True
    alice = create_reg(regform, 'Alice', state=RegistrationState.pending)
    bob = create_reg(regform, 'Bob', state=RegistrationState.pending)
    carol = create_reg(regform, 'Carol')
    other_event = create_reg(create_regform(create_event()), 'Dave', state=RegistrationState.pending)
    login(dummy_user)
    url = MODERATE_URLS['event'].format(id=dummy_event.id)

    resp = test_client.post(url, json={'registration_ids': [alice.id, carol.id, other_event.id], 'action': 'approve'})
    assert resp.json == {'changed': 1, 'skipped': 1, 'locked': 0}
    assert alice.state == RegistrationState.complete
    assert other_event.state == RegistrationState.pending
    notify.assert_called_once_with(alice, attach_rejection_reason=False, from_management=True)

    resp = test_client.post(
        url,
        json={
            'registration_ids': [bob.id],
            'action': 'reject',
            'rejection_reason': 'Full',
            'attach_rejection_reason': True,
        },
    )
    assert resp.json == {'changed': 1, 'skipped': 0, 'locked': 0}
    assert bob.state == RegistrationState.rejected
    assert bob.rejection_reason == 'Full'
    notify.assert_called_with(bob, attach_rejection_reason=True, from_management=True)

    assert test_client.post(url, json={'registration_ids': [bob.id], 'action': 'delete'}).status_code == 422


@pytest.mark.usefixtures('no_csrf_check')
def test_moderate_reset(dummy_category, create_event, create_regform, create_reg, dummy_user, login, test_client):
    dummy_category.update_principal(dummy_user, full_access=True)
    moderated = create_regform(create_event(category=dummy_category))
    moderated.moderation_enabled = True
    unmoderated = create_regform(create_event(category=dummy_category))
    registrations = (
        create_reg(moderated, 'Alice', state=RegistrationState.rejected),
        create_reg(moderated, 'Bob', state=RegistrationState.withdrawn),
        create_reg(moderated, 'Carol', checked_in=True),
        create_reg(moderated, 'Dave', state=RegistrationState.pending),
        create_reg(unmoderated, 'Eve', checked_in=True),
        create_reg(unmoderated, 'Hank', state=RegistrationState.unpaid),
        create_reg(moderated, 'Frank', state=RegistrationState.rejected),
    )
    create_reg(moderated, 'Frank').email = registrations[6].email
    locked_event = create_event(category=dummy_category)
    locked_form = create_regform(locked_event)
    locked_form.moderation_enabled = True
    locked = create_reg(locked_form, 'Gina', state=RegistrationState.rejected)
    locked_event.is_locked = True
    login(dummy_user)
    url = MODERATE_URLS['category'].format(id=dummy_category.id)

    ids = [r.id for r in (*registrations, locked)]
    resp = test_client.post(url, json={'registration_ids': ids, 'action': 'reset'})
    assert resp.json == {'changed': 3, 'skipped': 4, 'locked': 1}
    assert locked.state == RegistrationState.rejected
    assert [r.state for r in registrations] == [
        RegistrationState.pending,
        RegistrationState.pending,
        RegistrationState.pending,
        RegistrationState.pending,
        RegistrationState.complete,
        RegistrationState.unpaid,
        RegistrationState.rejected,
    ]
    assert not registrations[2].checked_in
    assert registrations[4].checked_in
