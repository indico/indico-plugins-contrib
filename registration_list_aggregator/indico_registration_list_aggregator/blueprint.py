# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from indico.core.plugins import IndicoPluginBlueprint

from indico_registration_list_aggregator.controllers import (
    RHAllRegistrations,
    RHAllRegistrationsData,
    RHCategoryRegistrations,
    RHCategoryRegistrationsData,
)


# no url_prefix: some pages are under an event, others under a category
blueprint = IndicoPluginBlueprint('registration_list_aggregator', __name__)

# event dashboard
blueprint.add_url_rule('/event/<int:event_id>/manage/registration/all-registrations/', 'all_registrations',
                       RHAllRegistrations)
blueprint.add_url_rule('/event/<int:event_id>/manage/registration/all-registrations/data', 'all_registrations_data',
                       RHAllRegistrationsData)

# category dashboard
blueprint.add_url_rule('/category/<int:category_id>/manage/registrations/', 'category_registrations',
                       RHCategoryRegistrations)
blueprint.add_url_rule('/category/<int:category_id>/manage/registrations/data', 'category_registrations_data',
                       RHCategoryRegistrationsData)
