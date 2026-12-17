# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from wtforms.fields import BooleanField

from indico.web.forms.base import IndicoForm
from indico.web.forms.widgets import SwitchWidget

from indico_affiliation_extras import _


class FocalPointPermissionsForm(IndicoForm):
    editing = BooleanField(
        _('Manage registrations'),
        widget=SwitchWidget(),
        description=_(
            'Focal points can register people for their own affiliations and modify or delete these registrations.'
        ),
    )
    moderation = BooleanField(
        _('Moderate registrations'),
        widget=SwitchWidget(),
        description=_(
            'Focal points can approve, reject, reset and withdraw the registrations of their own affiliations. '
            'When turned off, registrations they create on moderated forms await approval, and registrations '
            'they edit go back to pending on forms that reset approval on modification, unless the registration '
            'matches an invitation that skips moderation.'
        ),
    )
