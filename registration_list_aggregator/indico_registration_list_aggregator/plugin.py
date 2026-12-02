# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from flask import session

from indico.core import signals
from indico.core.plugins import IndicoPlugin, render_plugin_template, url_for_plugin
from indico.web.menu import SideMenuItem

from indico_registration_list_aggregator import _
from indico_registration_list_aggregator.blueprint import blueprint
from indico_registration_list_aggregator.views import WPAllRegistrations, WPCategoryRegistrations


class RegistrationListAggregatorPlugin(IndicoPlugin):
    """Registration List Aggregator

    Aggregated registration list dashboards.
    """

    configurable = False

    def init(self):
        super().init()
        self.template_hook('extra-registration-settings', self._inject_button)
        self.connect(signals.menu.items, self._category_sidemenu_items, sender='category-management-sidemenu')
        for page in (WPAllRegistrations, WPCategoryRegistrations):  # the same React page in both
            self.inject_bundle('main.js', page)
            self.inject_bundle('main.css', page)

    def get_blueprints(self):
        return blueprint

    def _inject_button(self, event, **kwargs):
        registration_count = sum(
            regform.get_managed_registration_count(session.user) for regform in event.registration_forms
        )
        return render_plugin_template(
            'see_all_registrations_button.html', event=event, registration_count=registration_count
        )

    def _category_sidemenu_items(self, sender, category, **kwargs):
        # the category management menu only shows to category managers, so no permission check is needed here
        return SideMenuItem(
            'registration_list_aggregator',
            _('Registrations'),
            url_for_plugin('registration_list_aggregator.category_registrations', category),
            weight=40,
            icon='users',
        )
