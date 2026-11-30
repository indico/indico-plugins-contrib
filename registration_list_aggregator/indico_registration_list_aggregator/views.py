# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from indico.core.plugins import WPJinjaMixinPlugin
from indico.modules.categories.views import WPCategoryManagement
from indico.modules.events.registration.views import WPManageRegistration
from indico.web.flask.util import url_for


class WPAllRegistrations(WPJinjaMixinPlugin, WPManageRegistration):
    pass


class WPCategoryRegistrations(WPJinjaMixinPlugin, WPCategoryManagement):
    def _get_parent_category_breadcrumb_url(self, category, management=False):
        # the breadcrumb's parent categories open this same page for them, instead of their "Content" page
        if not management:
            return category.url
        return url_for('plugin_registration_list_aggregator.category_registrations', category)
