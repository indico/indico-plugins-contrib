# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from flask import jsonify, request
from marshmallow import ValidationError
from werkzeug.exceptions import BadRequest

from indico.modules.admin.controllers.base import RHAdminBase

from indico_profile_affiliation_review.review import apply_selections, get_review_rows
from indico_profile_affiliation_review.schemas import MAX_SELECTIONS, apply_review_schema, review_rows_schema


class RHProfileAffiliationReview(RHAdminBase):
    def _process_GET(self):
        return jsonify(rows=review_rows_schema.dump(get_review_rows()), selection_limit=MAX_SELECTIONS)

    def _process_POST(self):
        try:
            selections = apply_review_schema.load(request.get_json())['selections']
        except ValidationError as exc:
            raise BadRequest from exc
        updated = apply_selections(selections)
        return jsonify(updated=updated, skipped=len(selections) - updated)
