# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from indico.core.plugins import IndicoPluginBlueprint

from indico_profile_affiliation_review.controllers import RHProfileAffiliationReview


blueprint = IndicoPluginBlueprint('profile_affiliation_review', __name__, url_prefix='/api/admin/affiliations')
blueprint.add_url_rule('/review-profiles', 'review', RHProfileAffiliationReview, methods=('GET', 'POST'))
