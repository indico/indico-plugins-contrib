# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from indico.core.plugins import WPJinjaMixinPlugin
from indico.modules.categories.views import WPCategoryManagement
from indico.modules.events.registration.views import WPManageRegistration


class WPAllRegistrations(WPJinjaMixinPlugin, WPManageRegistration):
    pass


class WPCategoryRegistrations(WPJinjaMixinPlugin, WPCategoryManagement):
    pass
