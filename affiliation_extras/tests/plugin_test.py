# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from datetime import timedelta

import email_validator
import pytest
from flask import session
from lxml.html import fromstring

from indico.core import signals
from indico.core.errors import UserValueError
from indico.core.notifications import make_email
from indico.modules.events.features.util import set_feature_enabled
from indico.modules.events.registration import REGISTRATION_PERMISSIONS
from indico.modules.events.registration.forms import EmailRegistrantsForm
from indico.modules.events.registration.models.invitations import RegistrationInvitation
from indico.modules.events.registration.models.registrations import RegistrationState
from indico.modules.logs import LogKind
from indico.modules.users.models.affiliations import Affiliation
from indico.modules.users.util import get_linked_events, merge_users
from indico.util.date_time import now_utc
from indico.util.user import make_user_search_token

from indico_affiliation_extras.fields import RepresentationField
from indico_affiliation_extras.focal_points import get_focal_affiliation_ids, set_focal_points
from indico_affiliation_extras.permissions import (
    get_focal_point_permissions,
    set_focal_point_management_enabled,
    set_focal_point_permissions,
)
from indico_affiliation_extras.util import get_catalog_affiliation_lists, get_default_catalog


pytest_plugins = 'indico.modules.events.registration.testing.fixtures'


SWITCHES = pytest.mark.parametrize(
    ('manage', 'moderate'),
    ((True, True), (True, False), (False, True), (False, False)),
    ids=('both', 'manage-only', 'moderate-only', 'neither'),
)


def _login(test_client, user):
    with test_client.session_transaction() as sess:
        sess.set_session_user(user)


def _csrf_token(test_client):
    # `no_csrf_check` only skips the request-level check; WTForms forms still compare against the session token.
    token = 'focal-point-csrf-token'
    with test_client.session_transaction() as sess:
        sess['_csrf_token'] = token
    return token


def _create_url(regform):
    return f'/event/{regform.event.id}/manage/registration/{regform.id}/registrations/create'


def _user_with_affiliation(create_user, db, id_, affiliation, **kwargs):
    user = create_user(id_, **kwargs)
    user.affiliation_link = affiliation
    db.session.flush()
    return user


def _registration_data(field, affiliation_id, email='new@example.test'):
    return {
        'email': email,
        'first_name': 'New',
        'last_name': 'Person',
        field.html_field_name: {'affiliation': {'id': affiliation_id, 'text': 'CERN'}},
    }


def _post_create(test_client, regform, affiliation_id, *, notify_user=False):
    field = next(field for field in regform.active_fields if field.input_type == RepresentationField.name)
    (affiliation_list,) = get_catalog_affiliation_lists(get_default_catalog(regform.event))
    payload = _registration_data(field, affiliation_id)
    payload[field.html_field_name]['representationId'] = affiliation_list.id
    payload['notify_user'] = notify_user
    return test_client.post(_create_url(regform), json=payload)


def _representation_data(registration):
    return next(data.data for data in registration.data if data.field_data.field.input_type == RepresentationField.name)


def _guardrail(regform, user, data, management):
    from indico_affiliation_extras.plugin import AffiliationExtrasPlugin

    AffiliationExtrasPlugin.instance._check_registration_pre_create(regform, user, data, management)


def _search_token(app, user):
    with app.test_request_context():
        session.set_session_user(user)
        return make_user_search_token()


@pytest.fixture
def setup_focal_point(
    db, create_user, create_catalog_affiliations, create_representation_field, create_representation_registration
):
    def _setup_focal_point(regform, *, user_id=1, full_manager=False):
        managed, other = create_catalog_affiliations(regform.event)
        field = create_representation_field(regform)
        in_range = create_representation_registration(field, managed.id)
        out_range = create_representation_registration(field, other.id)
        user = create_user(user_id)
        set_focal_points(managed, {user})
        set_focal_point_management_enabled(regform, True)
        if full_manager:
            regform.event.update_principal(user, full_access=True)
        db.session.flush()
        return user, in_range, out_range

    return _setup_focal_point


def _reglist_url(regform):
    return f'/event/{regform.event.id}/manage/registration/{regform.id}/registrations/'


@pytest.fixture
def create_focal_event(
    create_event,
    create_regform,
    create_event_catalog,
    create_representation_field,
    create_representation_registration,
):
    def _create_focal_event(affiliation, **kwargs):
        event = create_event(**kwargs)
        regform = create_regform(event)
        create_event_catalog(event, [affiliation])
        create_representation_registration(create_representation_field(regform), affiliation.id)
        set_focal_point_management_enabled(regform, True)
        return event

    return _create_focal_event


@pytest.fixture
def focal_point_client(test_client, db, dummy_regform, setup_focal_point):
    def _focal_point_client(*, manage, moderate):
        set_feature_enabled(dummy_regform.event, 'registration', True)
        dummy_regform.moderation_enabled = True
        user, in_range, out_range = setup_focal_point(dummy_regform)
        in_range.state = out_range.state = RegistrationState.pending
        set_focal_point_permissions(dummy_regform.event, editing=manage, moderation=moderate)
        db.session.flush()
        _login(test_client, user)
        return in_range, out_range

    return _focal_point_client


class TestRegistrationEmailFocalPoints:
    @pytest.mark.usefixtures('request_context', 'not_testing')
    def test_cc_lookup_queries_are_bounded(
        self,
        dummy_regform,
        setup_focal_point,
        create_representation_registration,
        count_queries,
    ):
        focal, mine, __ = setup_focal_point(dummy_regform)
        session.set_session_user(focal)
        field = next(field for field in dummy_regform.active_fields if field.input_type == RepresentationField.name)
        affiliation_id = next(iter(focal.focal_point_entries)).affiliation_id
        registrations = [mine, *(create_representation_registration(field, affiliation_id) for __ in range(99))]
        form = EmailRegistrantsForm(
            regform=dummy_regform,
            recipients=[registration.email for registration in registrations],
            registration_id=[registration.id for registration in registrations],
        )
        form.ext__affiliation_extras_cc_focal_points.data = True
        with count_queries() as count:
            for registration in registrations:
                email = make_email(to_list=registration.email, subject='Update', body='Update')
                signals.core.before_notification_send.send(
                    'registration-custom-email', email=email, registration=registration, form=form
                )
                assert email['cc'] == {focal.email}
        assert count() <= 10

    @pytest.mark.usefixtures('request_context')
    @pytest.mark.parametrize('state', ('enabled', 'disabled', 'no_representation'))
    def test_checkbox_only_shown_when_management_enabled(self, dummy_regform, setup_focal_point, state):
        focal, mine, __ = setup_focal_point(dummy_regform)
        session.set_session_user(focal)
        set_focal_point_management_enabled(dummy_regform, state != 'disabled')
        if state == 'no_representation':
            for field in dummy_regform.active_fields:
                if field.input_type == RepresentationField.name:
                    field.is_enabled = False
        form = EmailRegistrantsForm(regform=dummy_regform, recipients=[mine.email])

        assert ('ext__affiliation_extras_cc_focal_points' in form) is (state == 'enabled')
        if state == 'enabled':
            assert not form.ext__affiliation_extras_cc_focal_points.data

    @pytest.mark.usefixtures('request_context')
    def test_cc_focal_points_per_registration(self, dummy_regform, setup_focal_point):
        focal, mine, other = setup_focal_point(dummy_regform)
        session.set_session_user(focal)
        form = EmailRegistrantsForm(
            regform=dummy_regform, recipients=[mine.email, other.email], registration_id=[mine.id, other.id]
        )
        form.ext__affiliation_extras_cc_focal_points.data = True
        for registration, expected in ((mine, {focal.email}), (other, set())):
            email = make_email(to_list=registration.email, subject='Update', body='Please update your registration')
            signals.core.before_notification_send.send(
                'registration-custom-email', email=email, registration=registration, form=form
            )
            assert email['cc'] == expected

    @pytest.mark.usefixtures('request_context')
    def test_cc_focal_points_without_focal_point_permissions(self, dummy_regform, dummy_user, setup_focal_point):
        focal, registration, __ = setup_focal_point(dummy_regform)
        set_focal_point_permissions(dummy_regform.event, editing=False, moderation=False)
        session.set_session_user(dummy_user)
        form = EmailRegistrantsForm(
            regform=dummy_regform, recipients=[registration.email], registration_id=[registration.id]
        )
        form.ext__affiliation_extras_cc_focal_points.data = True
        email = make_email(to_list=registration.email, subject='Update', body='Update')

        signals.core.before_notification_send.send(
            'registration-custom-email', email=email, registration=registration, form=form
        )

        assert email['cc'] == {focal.email}

    @pytest.mark.usefixtures('request_context')
    @pytest.mark.parametrize(('enabled', 'checked'), ((True, False), (False, True)))
    def test_no_cc_when_unchecked_or_management_disabled(self, dummy_regform, setup_focal_point, enabled, checked):
        focal, registration, __ = setup_focal_point(dummy_regform)
        session.set_session_user(focal)
        form = EmailRegistrantsForm(
            regform=dummy_regform, recipients=[registration.email], registration_id=[registration.id]
        )
        form.ext__affiliation_extras_cc_focal_points.data = checked
        set_focal_point_management_enabled(dummy_regform, enabled)
        email = make_email(to_list=registration.email, cc_list=['manual@example.test'], subject='Update', body='Update')

        signals.core.before_notification_send.send(
            'registration-custom-email', email=email, registration=registration, form=form
        )

        assert email['cc'] == {'manual@example.test'}

    @pytest.mark.usefixtures('request_context')
    def test_cc_preserves_manual_addresses_and_deduplicates(self, db, dummy_regform, setup_focal_point, create_user):
        focal, registration, __ = setup_focal_point(dummy_regform)
        session.set_session_user(focal)
        affiliation = next(iter(focal.focal_point_entries)).affiliation
        registrant = create_user(2, email=registration.email)
        extra = create_user(3)
        set_focal_points(affiliation, {focal, registrant, extra})
        db.session.flush()
        form = EmailRegistrantsForm(
            regform=dummy_regform, recipients=[registration.email], registration_id=[registration.id]
        )
        form.ext__affiliation_extras_cc_focal_points.data = True
        email = make_email(
            to_list=registration.email.upper(),
            cc_list=[focal.email.upper(), 'manual@example.test'],
            subject='Update',
            body='Update',
        )

        signals.core.before_notification_send.send(
            'registration-custom-email', email=email, registration=registration, form=form
        )

        assert email['cc'] == {focal.email.upper(), extra.email, 'manual@example.test'}

    @pytest.mark.usefixtures('no_csrf_check')
    @pytest.mark.parametrize('checked', (True, False))
    def test_email_action_sends_per_registration_ccs(
        self, test_client, smtp, dummy_regform, dummy_user, setup_focal_point, checked
    ):
        focal, mine, other = setup_focal_point(dummy_regform)
        set_feature_enabled(dummy_regform.event, 'registration', True)
        dummy_regform.event.update_principal(dummy_user, full_access=True)
        _login(test_client, dummy_user)
        url = f'{_reglist_url(dummy_regform)}email'
        dialog = test_client.post(url, data={'registration_id': [mine.id, other.id]})
        assert dialog.status_code == 200
        data = {
            'registration_id': [mine.id, other.id],
            'sender_address': dummy_user.email,
            'subject': 'Registration update',
            'body': 'Please update your registration.',
            'cc_addresses': 'manual@example.test',
            'submitted': '1',
        }
        if checked:
            data['ext__affiliation_extras_cc_focal_points'] = 'y'
        with test_client.session_transaction() as sess:
            data['csrf_token'] = sess['_csrf_token']
        response = test_client.post(url, data=data)

        assert response.status_code == 200
        assert 'html' not in response.json, response.json
        assert len(smtp.outbox) == 2
        ccs = {mail['To']: set(mail['Cc'].split(', ')) for mail in smtp.outbox}
        assert ccs == {
            mine.email: {'manual@example.test', focal.email} if checked else {'manual@example.test'},
            other.email: {'manual@example.test'},
        }


class TestRegistrationCreation:
    @pytest.mark.usefixtures('request_context')
    @pytest.mark.parametrize('matching_field', (False, True))
    def test_pre_create_uses_the_submitted_fields_catalog(
        self, db, dummy_regform, create_user, create_event_catalog, create_representation_field, matching_field
    ):
        affiliation = Affiliation(name='Funding member')
        db.session.add(affiliation)
        funding = create_event_catalog(dummy_regform.event, [affiliation])
        create_event_catalog(dummy_regform.event, [])
        funding_field = create_representation_field(dummy_regform)
        funding_field.data = {'catalog_id': funding.catalog_id}
        default_field = create_representation_field(dummy_regform)
        focal = create_user(1)
        set_focal_points(affiliation, {focal})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()
        data = _registration_data(funding_field if matching_field else default_field, affiliation.id)

        if matching_field:
            _guardrail(dummy_regform, focal, data, True)
        else:
            with pytest.raises(UserValueError, match='your own affiliations'):
                _guardrail(dummy_regform, focal, data, True)

    @pytest.mark.usefixtures('request_context')
    def test_pre_create_allows_focal_with_managed_affiliation(
        self, db, dummy_regform, create_user, create_catalog_affiliations, create_representation_field
    ):
        managed, __ = create_catalog_affiliations(dummy_regform.event)
        field = create_representation_field(dummy_regform)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()

        _guardrail(dummy_regform, focal, _registration_data(field, managed.id), True)

    @pytest.mark.usefixtures('request_context')
    def test_pre_create_rejects_focal_without_managed_affiliation(
        self, db, dummy_regform, create_user, create_catalog_affiliations, create_representation_field
    ):
        managed, other = create_catalog_affiliations(dummy_regform.event)
        field = create_representation_field(dummy_regform)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()

        with pytest.raises(UserValueError):
            _guardrail(dummy_regform, focal, _registration_data(field, other.id), True)

    @pytest.mark.usefixtures('request_context')
    def test_pre_create_does_not_block_self_service(
        self, db, dummy_regform, create_user, create_catalog_affiliations, create_representation_field
    ):
        managed, other = create_catalog_affiliations(dummy_regform.event)
        field = create_representation_field(dummy_regform)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()

        _guardrail(dummy_regform, focal, _registration_data(field, other.id), False)

    @pytest.mark.usefixtures('request_context')
    def test_pre_create_never_blocks_full_manager(
        self, db, dummy_regform, create_user, create_catalog_affiliations, create_representation_field
    ):
        managed, other = create_catalog_affiliations(dummy_regform.event)
        field = create_representation_field(dummy_regform)
        manager = create_user(3)
        dummy_regform.event.update_principal(manager, full_access=True)
        set_focal_points(managed, {manager})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()

        _guardrail(dummy_regform, manager, _registration_data(field, other.id), True)

    @pytest.mark.usefixtures('request_context')
    def test_pre_create_blocked_on_disabled_form(
        self, db, dummy_regform, create_regform, create_user, create_catalog_affiliations, create_representation_field
    ):
        managed, __ = create_catalog_affiliations(dummy_regform.event)
        form_a, form_b = dummy_regform, create_regform(dummy_regform.event, title='Form B')
        field_a = create_representation_field(form_a)
        field_b = create_representation_field(form_b)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(form_b, True)
        db.session.flush()

        _guardrail(form_b, focal, _registration_data(field_b, managed.id), True)
        with pytest.raises(UserValueError):
            _guardrail(form_a, focal, _registration_data(field_a, managed.id), True)

    def test_core_create_reachable_by_focal_point(
        self, test_client, db, dummy_regform, create_user, create_catalog_affiliations, create_representation_field
    ):
        set_feature_enabled(dummy_regform.event, 'registration', True)
        create_representation_field(dummy_regform)
        managed, __ = create_catalog_affiliations(dummy_regform.event)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()

        _login(test_client, focal)
        resp = test_client.get(_create_url(dummy_regform))
        assert resp.status_code == 200

    def test_core_create_denies_plain_non_manager(
        self, test_client, dummy_regform, create_user, create_catalog_affiliations
    ):
        set_feature_enabled(dummy_regform.event, 'registration', True)
        create_catalog_affiliations(dummy_regform.event)

        _login(test_client, create_user(2))
        resp = test_client.get(_create_url(dummy_regform))
        assert resp.status_code == 403


class TestUserSearch:
    def test_user_search_drops_other_affiliation_users(
        self, test_client, app, db, dummy_regform, create_user, monkeypatch, create_catalog_affiliations
    ):
        monkeypatch.setitem(app.config, 'INDICO', {**app.config['INDICO'], 'ALLOW_PUBLIC_USER_SEARCH': False})
        managed, other = create_catalog_affiliations(dummy_regform.event)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        _user_with_affiliation(create_user, db, 10, managed, first_name='Bob', last_name='Shared')
        _user_with_affiliation(create_user, db, 11, other, first_name='Carol', last_name='Shared')
        db.session.flush()
        token = _search_token(app, focal)

        _login(test_client, focal)
        resp = test_client.get('/user/search/', query_string={'last_name': 'Shared', 'token': token})
        assert resp.status_code == 200
        returned_affiliation_ids = {u['affiliation_id'] for u in resp.json['users']}
        assert returned_affiliation_ids <= {managed.id}

    def test_user_search_unbounded_when_public_search_allowed(
        self, test_client, app, db, dummy_regform, create_user, create_catalog_affiliations
    ):
        managed, other = create_catalog_affiliations(dummy_regform.event)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        mine = _user_with_affiliation(create_user, db, 10, managed, first_name='Dan', last_name='Open')
        theirs = _user_with_affiliation(create_user, db, 11, other, first_name='Dana', last_name='Open')
        db.session.flush()
        token = _search_token(app, focal)

        _login(test_client, focal)
        resp = test_client.get('/user/search/', query_string={'last_name': 'Open', 'token': token})
        assert resp.status_code == 200
        returned_ids = {u['id'] for u in resp.json['users']}
        assert {mine.id, theirs.id} <= returned_ids

    def test_user_search_unbounded_for_admin_focal_point(
        self, test_client, app, db, dummy_regform, create_user, monkeypatch, create_catalog_affiliations
    ):
        monkeypatch.setitem(app.config, 'INDICO', {**app.config['INDICO'], 'ALLOW_PUBLIC_USER_SEARCH': False})
        managed, other = create_catalog_affiliations(dummy_regform.event)
        admin = create_user(1, admin=True)
        set_focal_points(managed, {admin})
        mine = _user_with_affiliation(create_user, db, 10, managed, first_name='Erin', last_name='Admin')
        theirs = _user_with_affiliation(create_user, db, 11, other, first_name='Frank', last_name='Admin')
        db.session.flush()
        token = _search_token(app, admin)

        _login(test_client, admin)
        resp = test_client.get('/user/search/', query_string={'last_name': 'Admin', 'token': token})
        assert resp.status_code == 200
        returned_ids = {u['id'] for u in resp.json['users']}
        assert {mine.id, theirs.id} <= returned_ids


class TestRegistrationFormSettings:
    def test_settings_save_persists_focal_point_toggle(self, dummy_regform, app, create_representation_field):
        from indico_affiliation_extras.permissions import focal_point_management_enabled
        from indico_affiliation_extras.plugin import AffiliationExtrasPlugin

        create_representation_field(dummy_regform)
        with app.test_request_context(method='POST', data={'focal_point_management': '1'}):
            AffiliationExtrasPlugin.instance._persist_focal_point_setting(dummy_regform)
        assert focal_point_management_enabled(dummy_regform) is True

        with app.test_request_context(method='POST', data={}):
            AffiliationExtrasPlugin.instance._persist_focal_point_setting(dummy_regform)
        assert focal_point_management_enabled(dummy_regform) is False

    def test_settings_save_leaves_event_wide_switches_alone(self, dummy_regform, app, create_representation_field):
        from indico_affiliation_extras.plugin import AffiliationExtrasPlugin

        create_representation_field(dummy_regform)
        set_focal_point_permissions(dummy_regform.event, editing=True, moderation=False)
        with app.test_request_context(method='POST', data={'focal_point_management': '1'}):
            AffiliationExtrasPlugin.instance._persist_focal_point_setting(dummy_regform)

        assert get_focal_point_permissions(dummy_regform.event) == {'registration_edit'}
        assert not dummy_regform.event.log_entries.has_rows()

    @pytest.mark.usefixtures('request_context')
    def test_settings_render_only_the_form_switch(self, dummy_regform, create_representation_field):
        from indico_affiliation_extras.plugin import AffiliationExtrasPlugin

        create_representation_field(dummy_regform)
        set_focal_point_management_enabled(dummy_regform, True)

        plugin = AffiliationExtrasPlugin.instance
        with plugin.plugin_context():
            html = plugin._render_regform_focal_point_setting(regform=dummy_regform)

        inputs = fromstring(f'<form>{html}</form>').inputs
        assert set(inputs.keys()) == {'focal_point_management'}
        assert inputs['focal_point_management'].checked

    @pytest.mark.usefixtures('request_context')
    @SWITCHES
    @pytest.mark.parametrize('management', (True, False), ids=('management-on', 'management-off'))
    def test_settings_render_hint_without_capabilities(
        self, dummy_regform, create_representation_field, management, manage, moderate
    ):
        from indico_affiliation_extras.plugin import AffiliationExtrasPlugin

        create_representation_field(dummy_regform)
        set_focal_point_management_enabled(dummy_regform, management)
        set_focal_point_permissions(dummy_regform.event, editing=manage, moderation=moderate)

        plugin = AffiliationExtrasPlugin.instance
        with plugin.plugin_context():
            html = plugin._render_regform_focal_point_setting(regform=dummy_regform)

        assert ('form-field-warning' in html) == (management and not manage and not moderate)


def _focal_point_permissions_url(event):
    return f'/event/{event.id}/manage/affiliation-extras/focal-point-permissions'


@pytest.mark.usefixtures('no_csrf_check')
class TestFocalPointPermissionsSettings:
    @pytest.fixture
    def manager_client(self, test_client, dummy_regform, dummy_user):
        set_feature_enabled(dummy_regform.event, 'registration', True)
        dummy_regform.event.update_principal(dummy_user, full_access=True)
        _login(test_client, dummy_user)
        return test_client

    @pytest.mark.parametrize('field', ('active', 'none', 'deleted-form'))
    def test_dashboard_links_to_switches(
        self, db, manager_client, dummy_regform, create_regform, create_representation_field, field
    ):
        event = dummy_regform.event
        if field == 'active':
            create_representation_field(dummy_regform)
        elif field == 'deleted-form':
            deleted_regform = create_regform(event, title='Deleted')
            create_representation_field(deleted_regform)
            deleted_regform.is_deleted = True
            db.session.flush()
            db.session.expire(event)

        resp = manager_client.get(f'/event/{event.id}/manage/registration/')

        assert resp.status_code == 200
        (button,) = fromstring(resp.data).xpath('//button[@data-href=$url]', url=_focal_point_permissions_url(event))
        if field == 'active':
            assert 'disabled' not in button.classes
            assert 'title' not in button.attrib
        else:
            assert 'disabled' in button.classes
            assert button.get('title') == 'Requires a registration form with a representation field'

    @pytest.mark.parametrize(
        ('role', 'status'),
        (('manager', 200), ('registration_manager', 200), ('focal_point', 403), ('user', 403)),
    )
    def test_access(self, test_client, dummy_regform, dummy_user, setup_focal_point, role, status):
        event = dummy_regform.event
        focal, __, __ = setup_focal_point(dummy_regform)
        user = focal if role == 'focal_point' else dummy_user
        if role == 'manager':
            event.update_principal(user, full_access=True)
        elif role == 'registration_manager':
            event.update_principal(user, add_permissions={'registration'})
        _login(test_client, user)

        resp = test_client.get(_focal_point_permissions_url(event))

        assert resp.status_code == status

    @pytest.mark.parametrize('method', ('get', 'post'))
    def test_rejected_without_representation_field(self, manager_client, dummy_regform, method):
        event = dummy_regform.event

        url = _focal_point_permissions_url(event)
        headers = {'X-Requested-With': 'XMLHttpRequest'}

        if method == 'get':
            resp = manager_client.get(url, headers=headers)
        else:
            resp = manager_client.post(url, headers=headers, data={'csrf_token': _csrf_token(manager_client)})

        assert resp.status_code == 400
        assert resp.json['error']['error_uuid'] is None
        assert get_focal_point_permissions(event) == {'registration_edit', 'registration_moderation'}
        assert not event.log_entries.filter_by(module='Registration').has_rows()

    @SWITCHES
    def test_dialog_shows_switches(self, manager_client, dummy_regform, create_representation_field, manage, moderate):
        create_representation_field(dummy_regform)
        set_focal_point_permissions(dummy_regform.event, editing=manage, moderation=moderate)

        resp = manager_client.get(_focal_point_permissions_url(dummy_regform.event))

        assert resp.status_code == 200
        (form,) = fromstring(resp.json['html']).xpath('//form')
        assert form.inputs['editing'].checked == manage
        assert form.inputs['moderation'].checked == moderate

    @SWITCHES
    @pytest.mark.parametrize(
        ('initially_manage', 'initially_moderate'),
        ((True, True), (True, False), (False, True), (False, False)),
        ids=('initially-both', 'initially-manage-only', 'initially-moderate-only', 'initially-neither'),
    )
    def test_save_updates_switches_and_logs(
        self,
        manager_client,
        dummy_regform,
        dummy_user,
        create_representation_field,
        manage,
        moderate,
        initially_manage,
        initially_moderate,
    ):
        event = dummy_regform.event
        create_representation_field(dummy_regform)
        set_focal_point_permissions(event, editing=initially_manage, moderation=initially_moderate)
        data = {'csrf_token': _csrf_token(manager_client)}
        if manage:
            data['editing'] = 'y'
        if moderate:
            data['moderation'] = 'y'

        resp = manager_client.post(_focal_point_permissions_url(event), data=data)

        assert resp.status_code == 200
        assert resp.json['success']
        permissions = get_focal_point_permissions(event)
        assert ('registration_edit' in permissions) == manage
        assert ('registration_moderation' in permissions) == moderate
        switches = {
            'Focal points can manage registrations': (initially_manage, manage),
            'Focal points can moderate registrations': (initially_moderate, moderate),
        }
        changes = {title: [old, new, 'bool'] for title, (old, new) in switches.items() if old != new}
        log = event.log_entries.filter_by(module='Registration')
        if not changes:
            assert not log.has_rows()
        else:
            entry = log.one()
            assert entry.kind == LogKind.change
            assert entry.summary == 'Focal point permissions changed'
            assert entry.user == dummy_user
            assert entry.data['Changes'] == {'_diff': True, **changes}


class TestFocalPointPermissions:
    def test_focal_point_bounded_to_own_affiliation(self, dummy_regform, setup_focal_point, get_scoped_list):
        focal, in_range, out_range = setup_focal_point(dummy_regform)

        assert in_range.can_manage(focal, 'registration_edit') is True
        assert out_range.can_manage(focal, 'registration_edit') is False
        assert in_range.can_manage(focal, 'registration') is False
        assert in_range.can_manage(focal, 'registration_checkin') is False
        assert get_scoped_list(dummy_regform, focal) == [in_range]
        assert dummy_regform.get_managed_registration_count(focal) == 1

    def test_focal_point_can_moderate_own_affiliation(self, dummy_regform, setup_focal_point):
        focal, in_range, out_range = setup_focal_point(dummy_regform)

        assert in_range.can_manage(focal, 'registration_moderation') is True
        assert out_range.can_manage(focal, 'registration_moderation') is False

    @SWITCHES
    def test_event_switches_select_granted_permissions(self, dummy_regform, setup_focal_point, manage, moderate):
        focal, in_range, out_range = setup_focal_point(dummy_regform)
        set_focal_point_permissions(dummy_regform.event, editing=manage, moderation=moderate)

        assert in_range.can_manage(focal, 'registration_edit') == manage
        assert in_range.can_manage(focal, 'registration_moderation') == moderate
        assert not out_range.can_manage(focal, 'registration_edit')
        assert not out_range.can_manage(focal, 'registration_moderation')
        assert not in_range.can_manage(focal, 'registration')

    @pytest.mark.parametrize('permission', (None, 'ANY', 'registration', 'registration_checkin'))
    def test_unrelated_permission_check_runs_no_queries(self, dummy_event, dummy_user, count_queries, permission):
        from indico_affiliation_extras.plugin import AffiliationExtrasPlugin

        with count_queries() as count:
            AffiliationExtrasPlugin.instance._grant_focal_point_registration_permissions(
                type(dummy_event), dummy_event, user=dummy_user, permission=permission
            )
        assert count() == 0

    @SWITCHES
    def test_event_switches_do_not_restrict_genuine_manager(
        self, dummy_regform, setup_focal_point, get_scoped_list, manage, moderate
    ):
        manager, in_range, out_range = setup_focal_point(dummy_regform, user_id=3, full_manager=True)
        set_focal_point_permissions(dummy_regform.event, editing=manage, moderation=moderate)

        for permission in ('registration_edit', 'registration_moderation'):
            assert in_range.can_manage(manager, permission)
            assert out_range.can_manage(manager, permission)
        assert set(get_scoped_list(dummy_regform, manager)) == {in_range, out_range}

    def test_focal_point_management_disabled_blocks_moderation(self, dummy_regform, setup_focal_point):
        focal, in_range, __ = setup_focal_point(dummy_regform)
        set_focal_point_management_enabled(dummy_regform, False)

        assert in_range.can_manage(focal, 'registration_moderation') is False

    @pytest.mark.parametrize('permission', REGISTRATION_PERMISSIONS)
    def test_genuine_registration_grant_also_focal_is_unrestricted(
        self, db, dummy_regform, setup_focal_point, get_scoped_list, permission
    ):
        focal, in_range, out_range = setup_focal_point(dummy_regform)
        dummy_regform.event.update_principal(focal, permissions={permission})
        db.session.flush()

        assert out_range.can_manage(focal, permission) is True
        assert set(get_scoped_list(dummy_regform, focal)) == {in_range, out_range}

    def test_genuine_manager_also_focal_is_unrestricted(self, dummy_regform, setup_focal_point, get_scoped_list):
        manager, in_range, out_range = setup_focal_point(dummy_regform, user_id=3, full_manager=True)

        assert in_range.can_manage(manager, 'registration_edit') is True
        assert out_range.can_manage(manager, 'registration_edit') is True
        assert set(get_scoped_list(dummy_regform, manager)) == {in_range, out_range}
        assert dummy_regform.get_managed_registration_count(manager) == 2

    def test_non_focal_user_unaffected(self, db, dummy_regform, create_user, setup_focal_point):
        from indico_affiliation_extras.plugin import AffiliationExtrasPlugin

        __, in_range, out_range = setup_focal_point(dummy_regform)
        outsider = create_user(9)
        db.session.flush()

        assert in_range.can_manage(outsider, 'registration_edit') is False
        assert out_range.can_manage(outsider, 'registration_edit') is False
        assert AffiliationExtrasPlugin.instance._filter_registration_list(dummy_regform, outsider) is None

    def test_focal_point_management_disabled_blocks_access(self, dummy_regform, setup_focal_point):
        focal, in_range, __ = setup_focal_point(dummy_regform)
        assert in_range.can_manage(focal, 'registration_edit') is True
        set_focal_point_management_enabled(dummy_regform, False)
        assert in_range.can_manage(focal, 'registration_edit') is False

    def test_per_form_toggle_isolates_forms(
        self,
        db,
        dummy_regform,
        create_regform,
        create_user,
        create_event_catalog,
        create_representation_field,
        create_representation_registration,
        get_scoped_list,
    ):
        event = dummy_regform.event
        managed = Affiliation(name='CERN')
        db.session.add(managed)
        db.session.flush()
        create_event_catalog(event, [managed])

        form_a, form_b = dummy_regform, create_regform(event, title='Form B')
        reg_a = create_representation_registration(create_representation_field(form_a), managed.id)
        reg_b = create_representation_registration(create_representation_field(form_b), managed.id)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(form_a, True)
        set_focal_point_management_enabled(form_b, True)
        db.session.flush()

        assert reg_a.can_manage(focal, 'registration_edit') is True
        assert reg_b.can_manage(focal, 'registration_edit') is True

        set_focal_point_management_enabled(form_a, False)
        assert reg_a.can_manage(focal, 'registration_edit') is False
        assert reg_b.can_manage(focal, 'registration_edit') is True
        assert get_scoped_list(form_a, focal) == []
        assert get_scoped_list(form_b, focal) == [reg_b]

    def test_focal_point_cannot_export(self, test_client, dummy_regform, setup_focal_point):
        set_feature_enabled(dummy_regform.event, 'registration', True)
        focal, __, __ = setup_focal_point(dummy_regform)
        with test_client.session_transaction() as sess:
            sess.set_session_user(focal)

        url = f'/event/{dummy_regform.event.id}/manage/registration/{dummy_regform.id}/registrations/registrations.csv'
        assert test_client.get(url).status_code == 403

    def test_focal_point_user_search_bounded_to_own_affiliation(
        self, dummy_regform, setup_focal_point, patch_indico_config
    ):
        patch_indico_config('ALLOW_PUBLIC_USER_SEARCH', False)
        focal, __, __ = setup_focal_point(dummy_regform)
        (managed_id,) = get_focal_affiliation_ids(focal)
        results = [{'id': 1, 'affiliation_id': managed_id}, {'id': 2, 'affiliation_id': None}]

        signals.users.filter_user_search_results.send(object(), user=focal, results=results)

        assert results == [{'id': 1, 'affiliation_id': managed_id}]


class TestRegistrationList:
    def test_reglist_reachable_by_focal_point(
        self, test_client, db, dummy_regform, create_user, create_representation_field, create_catalog_affiliations
    ):
        set_feature_enabled(dummy_regform.event, 'registration', True)
        create_representation_field(dummy_regform)
        managed, __ = create_catalog_affiliations(dummy_regform.event)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()

        _login(test_client, focal)
        resp = test_client.get(_reglist_url(dummy_regform))
        assert resp.status_code == 200

    def test_reglist_denies_plain_non_manager(
        self, test_client, dummy_regform, create_user, create_catalog_affiliations
    ):
        set_feature_enabled(dummy_regform.event, 'registration', True)
        create_catalog_affiliations(dummy_regform.event)

        _login(test_client, create_user(2))
        resp = test_client.get(_reglist_url(dummy_regform))
        assert resp.status_code == 403

    def test_reglist_reachable_by_manager(self, test_client, db, dummy_regform, dummy_user):
        set_feature_enabled(dummy_regform.event, 'registration', True)
        dummy_regform.event.update_principal(dummy_user, full_access=True)
        db.session.flush()

        _login(test_client, dummy_user)
        resp = test_client.get(_reglist_url(dummy_regform))
        assert resp.status_code == 200

    def test_manager_handler_unrestricted(self, db, dummy_regform, create_user, create_catalog_affiliations):
        from indico_affiliation_extras.plugin import AffiliationExtrasPlugin

        managed, __ = create_catalog_affiliations(dummy_regform.event)
        manager = create_user(3)
        set_focal_points(managed, {manager})
        dummy_regform.event.update_principal(manager, full_access=True)
        db.session.flush()

        assert AffiliationExtrasPlugin.instance._filter_registration_list(dummy_regform, manager) is None

    def test_generator_scopes_list_for_focal_point(
        self,
        db,
        dummy_regform,
        create_user,
        create_catalog_affiliations,
        create_representation_field,
        create_representation_registration,
        get_scoped_list,
    ):
        managed, other = create_catalog_affiliations(dummy_regform.event)
        field = create_representation_field(dummy_regform)
        mine = create_representation_registration(field, managed.id)
        create_representation_registration(field, other.id)

        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()

        assert get_scoped_list(dummy_regform, focal) == [mine]

    def test_generator_unrestricted_for_manager(
        self,
        db,
        dummy_regform,
        create_user,
        create_catalog_affiliations,
        create_representation_field,
        create_representation_registration,
        get_scoped_list,
    ):
        managed, other = create_catalog_affiliations(dummy_regform.event)
        field = create_representation_field(dummy_regform)
        mine = create_representation_registration(field, managed.id)
        theirs = create_representation_registration(field, other.id)

        manager = create_user(3)
        set_focal_points(managed, {manager})
        dummy_regform.event.update_principal(manager, full_access=True)
        db.session.flush()

        assert set(get_scoped_list(dummy_regform, manager)) == {mine, theirs}


class TestLinkedEvents:
    def test_linked_events_scoped_by_end_date(self, db, create_user, create_focal_event):
        managed = Affiliation(name='CERN')
        db.session.add(managed)
        db.session.flush()
        now = now_utc()
        ongoing = create_focal_event(managed, start_dt=now - timedelta(days=30), end_dt=now + timedelta(days=1))
        create_focal_event(managed, start_dt=now - timedelta(days=60), end_dt=now - timedelta(days=30))
        focal = create_user(1)
        set_focal_points(managed, {focal})
        db.session.flush()

        assert set(get_linked_events(focal, now - timedelta(days=7))) == {ongoing}

    @SWITCHES
    def test_linked_events_require_a_focal_point_permission(
        self, db, create_user, create_focal_event, manage, moderate
    ):
        managed = Affiliation(name='CERN')
        db.session.add(managed)
        db.session.flush()
        event = create_focal_event(managed)
        set_focal_point_permissions(event, editing=manage, moderation=moderate)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        db.session.flush()

        assert (event in get_linked_events(focal)) == (manage or moderate)

    def test_linked_events_not_truncated(self, db, create_user, create_focal_event):
        managed = Affiliation(name='CERN')
        db.session.add(managed)
        db.session.flush()
        events = {create_focal_event(managed) for __ in range(30)}
        focal = create_user(1)
        set_focal_points(managed, {focal})
        db.session.flush()

        assert set(get_linked_events(focal)) == events


class TestUserMerge:
    def test_merge_users_moves_focal_points(self, db, create_user):
        source, target = create_user(1), create_user(2)
        cern, mit, epfl = Affiliation(name='CERN'), Affiliation(name='MIT'), Affiliation(name='EPFL')
        db.session.add_all([cern, mit, epfl])
        db.session.flush()
        set_focal_points(cern, {source})
        set_focal_points(mit, {source, target})
        set_focal_points(epfl, {target})
        db.session.flush()

        merge_users(source, target)

        assert get_focal_affiliation_ids(target) == {cern.id, mit.id, epfl.id}
        assert get_focal_affiliation_ids(source) == set()


class TestRegistrationManagement:
    def test_registration_can_manage_grants_focal_point_edit(
        self,
        db,
        dummy_regform,
        create_user,
        create_event_catalog,
        create_representation_field,
        create_representation_registration,
    ):
        managed = Affiliation(name='CERN')
        db.session.add(managed)
        db.session.flush()
        create_event_catalog(dummy_regform.event, [managed])
        registration = create_representation_registration(create_representation_field(dummy_regform), managed.id)
        focal = create_user(1)
        set_focal_points(managed, {focal})
        set_focal_point_management_enabled(dummy_regform, True)
        db.session.flush()

        assert registration.can_manage(focal, 'registration_edit') is True
        assert registration.can_manage(focal, 'registration') is False
        assert registration.can_manage(create_user(2), 'registration_edit') is False


@pytest.mark.usefixtures('no_csrf_check')
class TestAffiliationContactsSave:
    @pytest.mark.parametrize(
        ('payload', 'expected'),
        (
            ({'name': 'Updated'}, [('Ops', ['ops@example.test'], [])]),
            ({'contact_lists': []}, []),
            (
                {'contact_lists': [{'name': 'New', 'emails': ['NEW@example.test'], 'inactive_emails': []}]},
                [('New', ['new@example.test'], [])],
            ),
            (
                {
                    'contact_lists': [
                        {
                            'name': 'Ops',
                            'emails': ['ops@example.test', 'off@example.test'],
                            'inactive_emails': ['OFF@example.test'],
                        }
                    ]
                },
                [('Ops', ['ops@example.test', 'off@example.test'], ['off@example.test'])],
            ),
            (
                {
                    'contact_lists': [
                        {
                            'name': 'Ops',
                            'emails': ['off@example.test'],
                            'inactive_emails': ['off@example.test'],
                        }
                    ]
                },
                [('Ops', ['off@example.test'], ['off@example.test'])],
            ),
        ),
    )
    def test_update(self, test_client, db, create_user, dummy_contact_affiliation, payload, expected):
        _login(test_client, create_user(1, admin=True))
        affiliation = dummy_contact_affiliation

        resp = test_client.patch(f'/api/admin/affiliations/{affiliation.id}', json=payload)

        assert resp.status_code == 204
        db.session.expire_all()
        assert [(lst.name, lst.emails, lst.inactive_emails) for lst in affiliation.contact_lists] == expected
        resp = test_client.get('/api/admin/affiliations')
        assert resp.status_code == 200
        saved = next(item for item in resp.json if item['id'] == affiliation.id)
        assert [(lst['name'], lst['emails'], lst['inactive_emails']) for lst in saved['contact_lists']] == expected

    @pytest.mark.parametrize(
        'contact_lists',
        (
            [{'name': 'New', 'emails': [], 'inactive_emails': []}],
            [{'name': 'New', 'emails': ['not-an-email'], 'inactive_emails': []}],
            [
                {'name': 'Ops', 'emails': ['a@example.test'], 'inactive_emails': []},
                {'name': 'ops', 'emails': ['b@example.test'], 'inactive_emails': []},
            ],
            [{'name': 'Ops', 'emails': ['ops@example.test']}],
            [{'name': 'Ops', 'emails': ['ops@example.test'], 'inactive_emails': ['off@example.test']}],
        ),
        ids=('empty-emails', 'malformed-email', 'duplicate-names', 'missing-inactive-emails', 'unknown-inactive-email'),
    )
    def test_rejected_update_preserves_contacts(
        self,
        test_client,
        db,
        create_user,
        dummy_contact_affiliation,
        contact_lists,
    ):
        _login(test_client, create_user(1, admin=True))
        affiliation = dummy_contact_affiliation

        resp = test_client.patch(
            f'/api/admin/affiliations/{affiliation.id}',
            json={'name': 'Changed', 'contact_lists': contact_lists},
        )

        assert resp.status_code == 422
        assert 'contact_lists' in resp.json['webargs_errors']
        db.session.expire_all()
        assert affiliation.name == 'CERN'
        assert [(lst.name, lst.emails, lst.inactive_emails) for lst in affiliation.contact_lists] == [
            ('Ops', ['ops@example.test'], [])
        ]

    def test_undeliverable_email_preserves_contacts(
        self,
        test_client,
        db,
        create_user,
        dummy_contact_affiliation,
        mocker,
    ):
        _login(test_client, create_user(1, admin=True))
        affiliation = dummy_contact_affiliation
        mocker.patch(
            'email_validator.validate_email',
            side_effect=email_validator.EmailUndeliverableError('No MX records'),
        )

        resp = test_client.patch(
            f'/api/admin/affiliations/{affiliation.id}',
            json={
                'contact_lists': [{'name': 'New', 'emails': ['new@example.test'], 'inactive_emails': []}],
            },
        )

        assert resp.status_code == 422
        assert 'contact_lists' in resp.json['webargs_errors']
        db.session.expire_all()
        assert [(lst.name, lst.emails, lst.inactive_emails) for lst in affiliation.contact_lists] == [
            ('Ops', ['ops@example.test'], [])
        ]


@pytest.mark.usefixtures('no_csrf_check', 'smtp')
class TestFocalPointSwitchActions:
    @SWITCHES
    @pytest.mark.parametrize(
        ('method', 'path', 'capability', 'state'),
        (
            ('get', '', None, RegistrationState.pending),
            ('get', 'create', 'manage', RegistrationState.pending),
            ('get', '{id}/edit', 'manage', RegistrationState.pending),
            ('post', 'delete', 'manage', RegistrationState.pending),
            ('post', '{id}/approve', 'moderate', RegistrationState.complete),
            ('post', '{id}/withdraw', 'moderate', RegistrationState.withdrawn),
            ('post', 'approve', 'moderate', RegistrationState.complete),
        ),
        ids=(
            'list',
            'create',
            'edit',
            'delete',
            'approve',
            'withdraw',
            'bulk-approve',
        ),
    )
    def test_actions_follow_switches(
        self, test_client, dummy_regform, focal_point_client, manage, moderate, method, path, capability, state
    ):
        in_range, __ = focal_point_client(manage=manage, moderate=moderate)
        allowed = {None: manage or moderate, 'manage': manage, 'moderate': moderate}[capability]

        url = _reglist_url(dummy_regform) + path.format(id=in_range.id)
        resp = getattr(test_client, method)(url, data={'registration_id': [in_range.id]})

        assert resp.status_code == (200 if allowed else 403)
        assert in_range.state == (state if allowed else RegistrationState.pending)
        assert in_range.is_deleted == (allowed and path == 'delete')

    @SWITCHES
    @pytest.mark.parametrize('bulk', (False, True), ids=('single', 'bulk'))
    def test_reject_follows_moderation_switch(
        self, test_client, dummy_regform, focal_point_client, manage, moderate, bulk
    ):
        in_range, __ = focal_point_client(manage=manage, moderate=moderate)
        data = {'rejection_reason': 'Duplicate', 'submitted': '1', 'csrf_token': _csrf_token(test_client)}
        if bulk:
            data['registration_id'] = [in_range.id]

        path = 'reject' if bulk else f'{in_range.id}/reject'
        resp = test_client.post(_reglist_url(dummy_regform) + path, data=data)

        assert resp.status_code == (200 if moderate else 403)
        assert in_range.state == (RegistrationState.rejected if moderate else RegistrationState.pending)

    @SWITCHES
    @pytest.mark.parametrize('bulk', (False, True), ids=('single', 'bulk'))
    @pytest.mark.parametrize(
        'state',
        (RegistrationState.complete, RegistrationState.rejected, RegistrationState.withdrawn),
        ids=('complete', 'rejected', 'withdrawn'),
    )
    def test_reset_follows_moderation_switch(
        self, test_client, db, dummy_regform, focal_point_client, manage, moderate, bulk, state
    ):
        in_range, __ = focal_point_client(manage=manage, moderate=moderate)
        in_range.state = state
        db.session.flush()

        data = {'registration_id': [in_range.id]} if bulk else {}
        path = 'reset' if bulk else f'{in_range.id}/reset'
        resp = test_client.post(_reglist_url(dummy_regform) + path, data=data)

        assert resp.status_code == (200 if moderate else 403)
        assert in_range.state == (RegistrationState.pending if moderate else state)

    @SWITCHES
    def test_create_follows_switches(self, test_client, dummy_regform, focal_point_client, manage, moderate):
        in_range, __ = focal_point_client(manage=manage, moderate=moderate)
        affiliation_id = _representation_data(in_range)['affiliation']['id']

        resp = _post_create(test_client, dummy_regform, affiliation_id)

        registration = dummy_regform.get_registration(email='new@example.test')
        if not manage:
            assert resp.status_code == 403
            assert registration is None
            return
        assert resp.status_code == 200
        (affiliation_list,) = get_catalog_affiliation_lists(get_default_catalog(dummy_regform.event))
        assert _representation_data(registration) == {
            'representation_id': affiliation_list.id,
            'representation_name': affiliation_list.name,
            'affiliation': {'id': affiliation_id, 'text': 'CERN'},
        }
        assert registration.state == (RegistrationState.complete if moderate else RegistrationState.pending)

    @SWITCHES
    def test_edit_follows_switches(self, test_client, dummy_regform, focal_point_client, manage, moderate):
        in_range, __ = focal_point_client(manage=manage, moderate=moderate)

        resp = test_client.post(f'{_reglist_url(dummy_regform)}{in_range.id}/edit', json={'first_name': 'Renamed'})

        assert resp.status_code == (200 if manage else 403)
        assert in_range.first_name == ('Renamed' if manage else 'Guinea')

    @pytest.mark.parametrize(
        ('moderate', 'expected_state'),
        ((True, RegistrationState.complete), (False, RegistrationState.pending)),
        ids=('moderation-on', 'moderation-off'),
    )
    def test_edit_resets_approval_without_moderation(
        self, test_client, db, dummy_regform, focal_point_client, moderate, expected_state
    ):
        in_range, __ = focal_point_client(manage=True, moderate=moderate)
        dummy_regform.reset_approval_on_modification = True
        in_range.state = RegistrationState.complete
        db.session.flush()

        resp = test_client.post(f'{_reglist_url(dummy_regform)}{in_range.id}/edit', json={'first_name': 'Renamed'})

        assert resp.status_code == 200
        assert in_range.state == expected_state

    @pytest.mark.parametrize('action', ('approve', 'reject', 'withdraw', 'edit'))
    def test_other_affiliation_registration_forbidden(self, test_client, dummy_regform, focal_point_client, action):
        __, out_range = focal_point_client(manage=True, moderate=True)

        url = f'{_reglist_url(dummy_regform)}{out_range.id}/{action}'
        resp = test_client.post(url)

        assert resp.status_code == 403
        assert out_range.state == RegistrationState.pending

    def test_bulk_moderation_skips_other_affiliations(self, test_client, dummy_regform, focal_point_client):
        in_range, out_range = focal_point_client(manage=False, moderate=True)

        resp = test_client.post(
            f'{_reglist_url(dummy_regform)}approve', data={'registration_id': [in_range.id, out_range.id]}
        )

        assert resp.status_code == 200
        assert in_range.state == RegistrationState.complete
        assert out_range.state == RegistrationState.pending

    def test_bulk_delete_skips_other_affiliations(self, test_client, dummy_regform, focal_point_client):
        in_range, out_range = focal_point_client(manage=True, moderate=False)

        resp = test_client.post(
            f'{_reglist_url(dummy_regform)}delete', data={'registration_id': [in_range.id, out_range.id]}
        )

        assert resp.status_code == 200
        assert in_range.is_deleted
        assert not out_range.is_deleted


@pytest.mark.usefixtures('no_csrf_check', 'smtp')
class TestFocalPointCreatedRegistrationState:
    @pytest.fixture
    def create_as(self, test_client, dummy_regform):
        def _create_as(user, *, notify_user=False):
            set_feature_enabled(dummy_regform.event, 'registration', True)
            (affiliation_id,) = get_focal_affiliation_ids(user)
            _login(test_client, user)
            resp = _post_create(test_client, dummy_regform, affiliation_id, notify_user=notify_user)
            assert resp.status_code == 200
            return dummy_regform.get_registration(email='new@example.test')

        return _create_as

    @pytest.fixture
    def state_updates(self):
        calls = []

        def _receiver(sender, previous_state, **kwargs):
            calls.append((previous_state, sender.state))

        with signals.event.registration_state_updated.connected_to(_receiver):
            yield calls

    @pytest.fixture
    def moderated_regform(self, dummy_regform):
        dummy_regform.moderation_enabled = True
        dummy_regform.message_pending = 'Awaiting approval'
        dummy_regform.message_complete = 'Registration confirmed'
        return dummy_regform

    def test_registration_is_pending_from_the_start(
        self, moderated_regform, setup_focal_point, create_as, state_updates
    ):
        focal, __, __ = setup_focal_point(moderated_regform)
        set_focal_point_permissions(moderated_regform.event, editing=True, moderation=False)

        registration = create_as(focal)

        assert registration.state == RegistrationState.pending
        assert state_updates == [(None, RegistrationState.pending)]

    def test_priced_registration_is_pending_then_unpaid_on_approval(
        self, moderated_regform, setup_focal_point, create_as
    ):
        focal, __, __ = setup_focal_point(moderated_regform)
        set_focal_point_permissions(moderated_regform.event, editing=True, moderation=False)
        set_feature_enabled(moderated_regform.event, 'payment', True)
        moderated_regform.base_price = 100

        registration = create_as(focal)

        assert registration.state == RegistrationState.pending
        assert registration.price == 100
        registration.update_state(approved=True)
        assert registration.state == RegistrationState.unpaid

    def test_creation_email_reflects_pending_state(self, smtp, moderated_regform, setup_focal_point, create_as):
        focal, __, __ = setup_focal_point(moderated_regform)
        set_focal_point_permissions(moderated_regform.event, editing=True, moderation=False)

        registration = create_as(focal, notify_user=True)

        (mail,) = (mail for mail in smtp.outbox if mail['To'] == registration.email)
        body = ''.join(part.get_payload(decode=True).decode() for part in mail.walk() if not part.is_multipart())
        assert 'Awaiting approval' in body
        assert 'Registration confirmed' not in body

    def test_invitation_skipping_moderation_stays_approved(self, moderated_regform, setup_focal_point, create_as):
        focal, __, __ = setup_focal_point(moderated_regform)
        set_focal_point_permissions(moderated_regform.event, editing=True, moderation=False)
        moderated_regform.invitations.append(
            RegistrationInvitation(
                skip_moderation=True, email='new@example.test', first_name='New', last_name='Person', affiliation=''
            )
        )

        assert create_as(focal).state == RegistrationState.complete

    def test_genuine_manager_registration_stays_approved(self, moderated_regform, setup_focal_point, create_as):
        manager, __, __ = setup_focal_point(moderated_regform, user_id=3, full_manager=True)
        set_focal_point_permissions(moderated_regform.event, editing=True, moderation=False)

        assert create_as(manager).state == RegistrationState.complete

    def test_unmoderated_form_registration_stays_complete(self, dummy_regform, setup_focal_point, create_as):
        focal, __, __ = setup_focal_point(dummy_regform)
        set_focal_point_permissions(dummy_regform.event, editing=True, moderation=False)

        assert create_as(focal).state == RegistrationState.complete
