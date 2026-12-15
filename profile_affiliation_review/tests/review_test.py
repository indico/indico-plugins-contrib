# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

import pytest
from werkzeug.datastructures import MultiDict

from indico.core.auth import multipass
from indico.modules.users.models.affiliations import Affiliation


REVIEW_URL = '/api/admin/affiliations/review-profiles'


@pytest.fixture
def login(test_client):
    def _login(user):
        with test_client.session_transaction() as sess:
            sess.set_session_user(user)
            sess['_csrf_token'] = 'test-csrf-token'
            return sess['_csrf_token']

    return _login


@pytest.fixture
def create_affiliation(db):
    def _create_affiliation(name, **kwargs):
        affiliation = Affiliation(name=name, **kwargs)
        db.session.add(affiliation)
        db.session.flush()
        return affiliation

    return _create_affiliation


def _scan(test_client):
    response = test_client.get(REVIEW_URL)
    assert response.status_code == 200
    return response.json


def _review_row(page, user):
    return next((row for row in page['rows'] if row['user']['id'] == user.id), None)


def _apply(test_client, csrf, selections):
    return test_client.post(REVIEW_URL, json={'selections': selections}, headers={'X-CSRF-Token': csrf})


@pytest.mark.parametrize('method', ('GET', 'POST'))
def test_review_requires_admin(test_client, dummy_user, login, method):
    csrf = login(dummy_user)
    response = test_client.open(REVIEW_URL, method=method, headers={'X-CSRF-Token': csrf})
    assert response.status_code == 403


@pytest.mark.parametrize('text', (' EUROPEAN   Research Centre ', 'ERC42', 'Research Lab'))
def test_scan_preselects_exact_matches(test_client, db, create_user, dummy_user, login, create_affiliation, text):
    login(create_user(1, admin=True))
    dummy_user.affiliation = text
    target = create_affiliation('European Research Centre', code='ERC42', country_code='CH', alt_names=['Research Lab'])
    create_affiliation('European Research Centre (retired)', alt_names=[text], is_deleted=True)
    create_affiliation('Completely Different')
    db.session.flush()

    row = _review_row(_scan(test_client), dummy_user)
    assert row['candidates'] == [
        {
            'id': target.id,
            'name': 'European Research Centre',
            'country_code': 'CH',
            'country_name': 'Switzerland',
            'code': 'ERC42',
            'alt_names': ['Research Lab'],
        }
    ]
    assert row['preselected_affiliation_id'] == target.id
    assert dummy_user.affiliation_id is None


@pytest.mark.parametrize(
    ('before', 'text_change'),
    (
        ('ERC', ['ERC', 'European Research Centre', 'string']),
        ('European Research Centre', None),
    ),
)
def test_apply_updates_only_selected_profile_and_records_audit(
    test_client, db, create_user, dummy_user, login, create_affiliation, before, text_change
):
    admin = create_user(1, admin=True)
    csrf = login(admin)
    other = create_user(2)
    stale = create_user(3)
    target = create_affiliation('European Research Centre', alt_names=['ERC'])
    dummy_user.affiliation = before
    other.affiliation = 'ERC'
    stale.affiliation = 'ERC'
    db.session.flush()

    stale.affiliation = 'Different Lab'
    db.session.flush()
    response = _apply(
        test_client,
        csrf,
        {
            dummy_user.id: {'before': before, 'affiliation_id': target.id},
            stale.id: {'before': 'ERC', 'affiliation_id': target.id},
        },
    )
    assert response.status_code == 200
    assert response.json == {'updated': 1, 'skipped': 1}
    assert dummy_user.affiliation_link == target
    assert dummy_user.affiliation == target.name
    assert other.affiliation_link is None
    assert stale.affiliation_link is None
    entry = dummy_user.log_entries.one()
    assert entry.user == admin
    assert entry.data['Changes'].get('Affiliation') == text_change
    assert entry.data['Changes']['Affiliation link'][1] == target.id


@pytest.mark.parametrize('change', ('text', 'whitespace', 'linked', 'target_deleted', 'target_missing'))
def test_apply_skips_stale_or_invalid_selection(
    test_client, db, create_user, dummy_user, login, create_affiliation, change
):
    csrf = login(create_user(1, admin=True))
    target = create_affiliation('European Research Centre', code='ERC')
    dummy_user.affiliation = 'ERC'
    db.session.flush()
    if change == 'text':
        dummy_user.affiliation = 'Something else'
    elif change == 'whitespace':
        dummy_user.affiliation = ' ERC '
    elif change == 'linked':
        dummy_user.affiliation_link = create_affiliation('Other Lab')
    elif change == 'target_deleted':
        target.is_deleted = True
    db.session.flush()
    before_apply = dummy_user.affiliation

    target_id = target.id + 1 if change == 'target_missing' else target.id
    response = _apply(test_client, csrf, {dummy_user.id: {'before': 'ERC', 'affiliation_id': target_id}})
    assert response.status_code == 200
    assert response.json == {'updated': 0, 'skipped': 1}
    assert dummy_user.affiliation == before_apply
    assert dummy_user.affiliation_link != target
    assert dummy_user.log_entries.count() == 0


def test_scan_orders_exact_match_before_close_match(
    test_client, db, create_user, dummy_user, login, create_affiliation
):
    login(create_user(1, admin=True))
    dummy_user.affiliation = 'European Research Centre'
    create_affiliation('European Research Centres')
    create_affiliation('Research Centre in Geneva', alt_names=['European Research Centre'])
    db.session.flush()

    row = _review_row(_scan(test_client), dummy_user)
    assert [candidate['name'] for candidate in row['candidates']] == [
        'Research Centre in Geneva',
        'European Research Centres',
    ]
    assert row['preselected_affiliation_id'] is None


def test_scan_uses_country_from_profile_text(test_client, db, create_user, dummy_user, login, create_affiliation):
    login(create_user(1, admin=True))
    dummy_user.affiliation = 'European Research Centre, Switzerland'
    create_affiliation('European Research Centre', country_code='FR')
    create_affiliation('European Research Centre', country_code='CH')
    db.session.flush()

    row = _review_row(_scan(test_client), dummy_user)
    assert [candidate['country_name'] for candidate in row['candidates']] == ['Switzerland', 'France']
    assert row['preselected_affiliation_id'] is None


def test_scan_preselects_sole_exact_core_result(test_client, db, create_user, dummy_user, login, create_affiliation):
    login(create_user(1, admin=True))
    dummy_user.affiliation = 'European Research Centre'
    create_affiliation('European Research Centre')
    create_affiliation('European Reseorch Centre')
    db.session.flush()

    row = _review_row(_scan(test_client), dummy_user)
    [candidate] = row['candidates']
    assert candidate['name'] == 'European Research Centre'
    assert row['preselected_affiliation_id'] == candidate['id']


def test_scan_leaves_sole_prefix_match_unselected(test_client, db, create_user, dummy_user, login, create_affiliation):
    login(create_user(1, admin=True))
    dummy_user.affiliation = 'European Research'
    create_affiliation('European Research Centre')
    db.session.flush()

    row = _review_row(_scan(test_client), dummy_user)
    assert len(row['candidates']) == 1
    assert row['preselected_affiliation_id'] is None


def test_scan_leaves_typos_core_cannot_match_unmatched(
    test_client, db, create_user, dummy_user, login, create_affiliation
):
    login(create_user(1, admin=True))
    dummy_user.affiliation = 'European Research Centrr'
    create_affiliation('European Research Centre')
    db.session.flush()

    row = _review_row(_scan(test_client), dummy_user)
    assert row['candidates'] == []
    assert row['preselected_affiliation_id'] is None


def test_scan_shows_unmatched_and_excludes_ineligible_profiles(test_client, db, create_user, login, create_affiliation):
    login(create_user(1, admin=True))
    target = create_affiliation('CERN')
    create_user(2, 'Unmatched', 'Profile').affiliation = 'Different Lab'
    create_user(3, 'Blank', 'Profile').affiliation = ' \t\n'
    linked = create_user(4, 'Linked', 'Profile')
    linked.affiliation = 'CERN'
    linked.affiliation_link = target
    deleted = create_user(5, 'Deleted', 'Profile')
    deleted.affiliation = 'CERN'
    deleted.is_deleted = True
    pending = create_user(6, 'Pending', 'Profile')
    pending.affiliation = 'CERN'
    pending.is_pending = True
    db.session.flush()

    [row] = _scan(test_client)['rows']
    assert row['user'] == {
        'id': 2,
        'full_name': 'Unmatched Profile',
        'email': '2@example.test',
        'affiliation': 'Different Lab',
    }
    assert row['candidates'] == []


def test_apply_accepts_active_target_outside_suggestions(
    test_client, db, create_user, dummy_user, login, create_affiliation
):
    login(create_user(1, admin=True))
    dummy_user.affiliation = ' CERN '
    create_affiliation('CERN')
    target = create_affiliation('Other Lab')
    db.session.flush()
    row = _review_row(_scan(test_client), dummy_user)
    assert [candidate['name'] for candidate in row['candidates']] == ['CERN']

    target.name = 'Renamed Laboratory'
    db.session.flush()
    csrf = login(create_user(2, admin=True))
    response = _apply(test_client, csrf, {dummy_user.id: {'before': ' CERN ', 'affiliation_id': target.id}})
    assert response.status_code == 200
    assert response.json == {'updated': 1, 'skipped': 0}
    assert dummy_user.affiliation_link == target
    assert dummy_user.affiliation == 'Renamed Laboratory'


def test_apply_requires_csrf_token(test_client, create_user, login):
    login(create_user(1, admin=True))
    response = test_client.post(REVIEW_URL)
    assert response.status_code == 400


def test_synchronized_affiliation_is_excluded_and_cannot_be_applied(
    test_client, db, create_user, create_identity, dummy_user, login, create_affiliation, monkeypatch
):
    csrf = login(create_user(1, admin=True))
    create_identity(dummy_user, 'indico', 'tester', data=MultiDict({'affiliation': 'CERN'}))
    dummy_user.affiliation = 'CERN'
    target = create_affiliation('CERN')
    db.session.flush()
    assert _review_row(_scan(test_client), dummy_user) is not None

    monkeypatch.setitem(multipass.identity_providers['indico'].settings, 'synced_fields', {'affiliation'})
    assert _review_row(_scan(test_client), dummy_user) is None
    response = _apply(test_client, csrf, {dummy_user.id: {'before': 'CERN', 'affiliation_id': target.id}})
    assert response.json == {'updated': 0, 'skipped': 1}
    assert dummy_user.affiliation_link is None

    dummy_user.synced_fields = set()
    db.session.flush()
    assert len(_review_row(_scan(test_client), dummy_user)['candidates']) == 1


def test_scan_returns_all_eligible_profiles(test_client, db, create_user, login):
    login(create_user(1, admin=True))
    for id_ in range(2, 28):
        create_user(id_, first_name=f'Profile {id_}', last_name='Test').affiliation = 'Unmatched Lab'
    db.session.flush()

    result = _scan(test_client)
    assert [row['user']['id'] for row in result['rows']] == list(range(2, 28))
