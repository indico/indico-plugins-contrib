# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from indico.core.plugins import IndicoPlugin
from indico.modules.users.views import WPAffiliationsDashboard

from indico_profile_affiliation_review.blueprint import blueprint


class ProfileAffiliationReviewPlugin(IndicoPlugin):
    """Profile Affiliation Review

    Suggest predefined affiliations for administrator review and approval.
    """

    configurable = False

    def init(self):
        super().init()
        self.inject_bundle('main.js', WPAffiliationsDashboard)
        self.inject_bundle('main.css', WPAffiliationsDashboard)

    def get_blueprints(self):
        return blueprint
