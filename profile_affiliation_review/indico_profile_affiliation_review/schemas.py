# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from marshmallow import fields, validate

from indico.core.marshmallow import mm
from indico.modules.users.schemas import AffiliationSchema, UserSchema
from indico.web.flask.util import url_for


MAX_SELECTIONS = 250
_ID_RANGE = validate.Range(min=1, max=2**31 - 1)


class ReviewSelectionSchema(mm.Schema):
    before = fields.String(required=True)
    affiliation_id = fields.Integer(required=True, strict=True, validate=_ID_RANGE)


class ApplyReviewSchema(mm.Schema):
    selections = fields.Dict(
        keys=fields.Integer(validate=_ID_RANGE),
        values=fields.Nested(ReviewSelectionSchema),
        required=True,
        validate=validate.Length(max=MAX_SELECTIONS),
    )


class ReviewRowSchema(mm.Schema):
    user = fields.Nested(UserSchema, only=('id', 'full_name', 'email', 'affiliation'))
    profile_url = fields.Method('_get_profile_url')
    candidates = fields.List(fields.Nested(AffiliationSchema, only=('id', 'name', 'code', 'alt_names', 'country_code')))
    preselected_affiliation_id = fields.Integer(allow_none=True)

    def _get_profile_url(self, row):
        return url_for('users.user_profile', row.user)


review_rows_schema = ReviewRowSchema(many=True)
apply_review_schema = ApplyReviewSchema()
