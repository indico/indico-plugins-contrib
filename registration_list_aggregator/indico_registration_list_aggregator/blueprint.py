# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from indico.core.plugins import IndicoPluginBlueprint

from indico_registration_list_aggregator.controllers import (
    RHAllRegistrations,
    RHAllRegistrationsCheckIn,
    RHAllRegistrationsColumns,
    RHAllRegistrationsData,
    RHAllRegistrationsModerate,
    RHAllRegistrationsSelection,
    RHCategoryRegistrations,
    RHCategoryRegistrationsColumns,
    RHCategoryRegistrationsData,
    RHCategoryRegistrationsModerate,
    RHCategoryRegistrationsSelection,
)


blueprint = IndicoPluginBlueprint('registration_list_aggregator', __name__, event_feature='registration')

blueprint.add_url_rule(
    '/event/<int:event_id>/manage/registration/all-registrations/', 'all_registrations', RHAllRegistrations
)
blueprint.add_url_rule(
    '/event/<int:event_id>/manage/registration/api/all-registrations', 'api_all_registrations', RHAllRegistrationsData
)
blueprint.add_url_rule(
    '/event/<int:event_id>/manage/registration/api/all-registrations/columns',
    'api_all_registrations_columns',
    RHAllRegistrationsColumns,
)
blueprint.add_url_rule(
    '/event/<int:event_id>/manage/registration/api/all-registrations/selection',
    'api_all_registrations_selection',
    RHAllRegistrationsSelection,
)
blueprint.add_url_rule(
    '/event/<int:event_id>/manage/registration/api/all-registrations/check-in',
    'api_all_registrations_check_in',
    RHAllRegistrationsCheckIn,
    methods=('POST',),
)
blueprint.add_url_rule(
    '/event/<int:event_id>/manage/registration/api/all-registrations/moderate',
    'api_all_registrations_moderate',
    RHAllRegistrationsModerate,
    methods=('POST',),
)
blueprint.add_url_rule(
    '/category/<int:category_id>/manage/registrations/', 'category_registrations', RHCategoryRegistrations
)
blueprint.add_url_rule(
    '/category/<int:category_id>/manage/api/registrations', 'api_category_registrations', RHCategoryRegistrationsData
)
blueprint.add_url_rule(
    '/category/<int:category_id>/manage/api/registrations/columns',
    'api_category_registrations_columns',
    RHCategoryRegistrationsColumns,
)
blueprint.add_url_rule(
    '/category/<int:category_id>/manage/api/registrations/selection',
    'api_category_registrations_selection',
    RHCategoryRegistrationsSelection,
)
blueprint.add_url_rule(
    '/category/<int:category_id>/manage/api/registrations/moderate',
    'api_category_registrations_moderate',
    RHCategoryRegistrationsModerate,
    methods=('POST',),
)
