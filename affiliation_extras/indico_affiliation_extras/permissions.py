# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

# Focal points get `FOCAL_POINT_PERMISSIONS` dynamically via `acl.can_manage` (no ACL entry), bounded
# by the blacklist signals; any genuine registration grant prevails.

from indico.core.db import db
from indico.modules.categories.models.categories import Category
from indico.modules.categories.models.principals import CategoryPrincipal
from indico.modules.events.models.events import Event
from indico.modules.events.models.principals import EventPrincipal
from indico.modules.events.registration import REGISTRATION_PERMISSIONS
from indico.util.user import iter_acl

from indico_affiliation_extras.fields import RepresentationField
from indico_affiliation_extras.focal_points import focal_affiliations_for_event
from indico_affiliation_extras.settings import event_settings


FOCAL_POINT_PERMISSIONS = ('registration_edit', 'registration_moderation')
# Registration permissions whose pages open a user picker; holders of other event permissions stay bounded.
USER_SEARCH_EVENT_PERMISSIONS = ('registration', 'registration_edit')


def focal_point_management_enabled(regform):
    if not regform_has_representation_field(regform):
        return False
    enabled = event_settings.get(regform.event, 'focal_point_enabled_regform_ids')
    return regform.id in enabled


def set_focal_point_management_enabled(regform, enabled):
    enabled_ids = set(event_settings.get(regform.event, 'focal_point_enabled_regform_ids'))
    if enabled:
        enabled_ids.add(regform.id)
    else:
        enabled_ids.discard(regform.id)
    event_settings.set(regform.event, 'focal_point_enabled_regform_ids', sorted(enabled_ids))


def regform_has_representation_field(regform):
    return any(field.input_type == RepresentationField.name for field in regform.active_fields)


def event_has_focal_managed_regform(event):
    return any(
        focal_point_management_enabled(regform) for regform in event.registration_forms if not regform.is_deleted
    )


def has_genuine_registration_management(event, user):
    """Whether ``user`` holds a real registration grant (not the dynamic focal-point one)."""
    if user is None:
        return False
    if event.can_manage(user):
        return True
    return any(
        user in entry.principal
        and any(entry.has_management_permission(permission, explicit=True) for permission in REGISTRATION_PERMISSIONS)
        for entry in iter_acl(event.acl_entries)
    )


def has_genuine_management(user):
    """Whether ``user`` holds a real grant (not the dynamic focal-point one) to manage registrations or add events."""
    # Only direct ACL entries count, not those inherited through groups or roles.
    manages_registrations = (
        user.in_event_acls
        .join(Event)
        .filter(
            ~Event.is_deleted,
            db.or_(*(EventPrincipal.has_management_permission(p) for p in USER_SEARCH_EVENT_PERMISSIONS)),
        )
        .has_rows()
    )
    if manages_registrations:
        return True
    return (
        user.in_category_acls
        .join(Category)
        .filter(~Category.is_deleted, CategoryPrincipal.has_management_permission('create'))
        .has_rows()
    )


def is_scoped_focal_point(event, user):
    if not focal_affiliations_for_event(user, event):
        return False
    if has_genuine_registration_management(event, user):
        return False
    return event_has_focal_managed_regform(event)
