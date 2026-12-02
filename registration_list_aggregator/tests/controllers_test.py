# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

import pytest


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
        # can moderate some registrations (e.g. a focal point) but doesn't manage the registrations: like core's
        # "Registration" management page, this list needs the `registration` permission
        ('registration_moderation', 403),
    ),
)
@pytest.mark.parametrize('url', EVENT_URLS)
def test_event_access(dummy_event, create_user, login, test_client, permission, status, url):
    user = create_user(2)
    if permission == 'full':
        dummy_event.update_principal(user, full_access=True)
    elif permission:
        dummy_event.update_principal(user, permissions={permission})
    login(user)
    assert test_client.get(url.format(id=dummy_event.id)).status_code == status


@pytest.mark.parametrize(
    ('manager', 'status'),
    (
        (None, 403),
        ('event', 403),  # managing an event of the category isn't enough
        ('category', 200),
    ),
)
@pytest.mark.parametrize('url', CATEGORY_URLS)
def test_category_access(dummy_category, dummy_event, create_user, login, test_client, manager, status, url):
    user = create_user(2)
    if manager == 'category':
        dummy_category.update_principal(user, full_access=True)
    elif manager == 'event':
        dummy_event.update_principal(user, full_access=True)
    login(user)
    assert test_client.get(url.format(id=dummy_category.id)).status_code == status


def test_category_includes_subcategories(
    dummy_category, create_category, create_event, create_regform, create_reg, create_user, login, test_client, db
):
    manager = create_user(2)
    dummy_category.update_principal(manager, full_access=True)
    subcategory = create_category(43, parent=dummy_category)
    other_category = create_category(44)
    create_reg(create_regform(create_event(1, title='Here', category=dummy_category)), 'Alice')
    create_reg(create_regform(create_event(2, title='In a subcategory', category=subcategory)), 'Bob')
    create_reg(create_regform(create_event(3, title='Elsewhere', category=other_category)), 'Carol')
    deleted_event = create_event(4, title='Deleted', category=dummy_category)
    create_reg(create_regform(deleted_event), 'Dave')
    deleted_event.is_deleted = True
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
    for name in ('Alice', 'Bob', 'Carol'):
        create_reg(regform, name)
    login(dummy_user)
    url = f'/event/{dummy_event.id}/manage/registration/api/all-registrations'
    # filters as `filter=<key>=<value>`, once per selected option
    resp = test_client.get(
        url,
        query_string=[
            ('filter', f'form={regform.id}'),
            ('q', 'o'),
            ('sort', 'full_name'),
            ('direction', 'desc'),
            ('per_page', '25'),
        ],
    )
    assert [row['full_name'] for row in resp.json['registrations']] == ['Carol Test', 'Bob Test']
    assert resp.json['total'] == 2
    resp = test_client.get(url + '/selection', query_string={'q': 'Alice'})
    assert [row['id'] for row in resp.json] == [regform.registrations[0].id]
    # values the page never sends are rejected
    for args in ({'per_page': '7'}, {'page': '0'}, {'direction': 'up'}):
        assert test_client.get(url, query_string=args).status_code == 422


def test_pages_render(dummy_event, dummy_category, dummy_user, login, test_client):
    dummy_event.update_principal(dummy_user, full_access=True)
    dummy_category.update_principal(dummy_user, full_access=True)
    login(dummy_user)
    page = test_client.get(f'/event/{dummy_event.id}/manage/registration/all-registrations/').text
    assert 'setupAllRegistrations' in page
    for url in ('api/all-registrations"', 'api/all-registrations/columns"', 'api/all-registrations/selection"'):
        assert f'/event/{dummy_event.id}/manage/registration/{url}' in page
    page = test_client.get(f'/category/{dummy_category.id}/manage/registrations/').text
    assert '"multiEvent":true' in page
    for url in ('registrations"', 'registrations/columns"', 'registrations/selection"'):
        assert f'/category/{dummy_category.id}/manage/api/{url}' in page


def test_category_breadcrumbs(dummy_category, create_category, dummy_user, login, test_client):
    """The parent categories in the breadcrumbs open their own Registrations page (core's management pages do it)."""
    subcategory = create_category(43, title='Sub', parent=dummy_category)
    dummy_category.update_principal(dummy_user, full_access=True)
    login(dummy_user)
    page = test_client.get(f'/category/{subcategory.id}/manage/registrations/').text
    assert f'href="/category/{dummy_category.id}/manage/registrations/"' in page
