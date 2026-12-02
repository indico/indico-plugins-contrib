# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

import pytest

from indico.core.plugins import IndicoPlugin
from indico.modules.events.registration.controllers.management.fields import _fill_form_field_with_data
from indico.modules.events.registration.models.form_fields import RegistrationFormField
from indico.modules.events.registration.models.registrations import Registration, RegistrationData, RegistrationState
from indico.modules.events.registration.models.tags import RegistrationTag


pytest_plugins = ['indico.modules.events.registration.testing.fixtures']


@pytest.fixture(autouse=True)
def _plugin_manifest(mocker):
    # the pages inject the plugin's JS/CSS, whose webpack manifest doesn't exist in tests
    mocker.patch.object(IndicoPlugin, 'manifest')


@pytest.fixture
def create_field(db):
    """Return a callable that adds a field to a registration form (by default to its first section)."""

    def _create_field(regform, title, input_type='text', *, section=None, **data):
        field = RegistrationFormField(parent=section or regform.sections[0], registration_form=regform)
        _fill_form_field_with_data(field, {'title': title, 'input_type': input_type, 'is_required': False, **data})
        db.session.flush()
        return field

    return _create_field


@pytest.fixture
def create_reg(db, create_user):
    """Return a callable that creates a registration, with answers for some fields and tags.

    :param answers: {field: data as stored, e.g. 'Vegan' or {choice id: 1}}
    """
    user_ids = iter(range(2000, 3000))

    def _create_reg(regform, first_name, *, answers=None, tags=(), **kwargs):
        user = create_user(next(user_ids), first_name=first_name, last_name='Test')
        kwargs.setdefault('state', RegistrationState.complete)
        registration = Registration(
            registration_form=regform,
            user=user,
            email=user.email,
            first_name=first_name,
            last_name='Test',
            currency='USD',
            **kwargs,
        )
        for field, data in (answers or {}).items():
            registration.data.append(RegistrationData(field_data=field.current_data, data=data))
        registration.tags = set(tags)
        db.session.flush()
        return registration

    return _create_reg


@pytest.fixture
def create_tag(db):
    """Return a callable that creates a registration tag in an event."""

    def _create_tag(event, title, color='red'):
        tag = RegistrationTag(event=event, title=title, color=color)
        db.session.flush()
        return tag

    return _create_tag
