# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from flask import jsonify, session

from indico.modules.categories.controllers.base import RHManageCategoryBase
from indico.modules.events import Event
from indico.modules.events.registration.controllers.management import RHManageRegFormsBase

from indico_registration_list_aggregator.lists import AllRegistrationsList
from indico_registration_list_aggregator.views import WPAllRegistrations, WPCategoryRegistrations


class RHAllRegistrations(RHManageRegFormsBase):
    """The page with the list of all registrations of the event.

    It is rendered without the registrations, which the page loads from `RHAllRegistrationsData` right after.
    """

    def _process(self):
        return WPAllRegistrations.render_template('all_registrations.html', self.event)


class RHAllRegistrationsData(RHManageRegFormsBase):
    """The list's data as JSON: loaded by the page when it opens, and again after an action (e.g. check-in)."""

    def _process(self):
        return jsonify(AllRegistrationsList([self.event], session.user).get_data())


class RHCategoryRegistrations(RHManageCategoryBase):
    """The page with the registrations of every event in a category and its subcategories.

    It is rendered without the registrations, which the page loads from `RHCategoryRegistrationsData` right after.
    """

    def _process(self):
        # 'registration_list_aggregator' is the menu item to highlight (see plugin.py)
        return WPCategoryRegistrations.render_template('category_registrations.html', self.category,
                                                       'registration_list_aggregator')


class RHCategoryRegistrationsData(RHManageCategoryBase):
    """The list's data as JSON: loaded by the page when it opens, and again after an action."""

    def _process(self):
        # events whose chain of parent categories contains this one, i.e. in it or in any of its subcategories;
        # no per-event permission check is needed: a category manager manages every event inside it
        events = (Event.query
                  .filter(Event.category_chain_overlaps(self.category.id), ~Event.is_deleted)
                  .order_by(Event.start_dt.desc())
                  .all())
        return jsonify(AllRegistrationsList(events, session.user).get_data())
