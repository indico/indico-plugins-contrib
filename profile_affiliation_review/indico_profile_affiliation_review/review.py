# This file is part of the third-party Indico plugins.
# Copyright (C) 2026 CERN
#
# The third-party Indico plugins are free software; you can
# redistribute them and/or modify them under the terms of the;
# MIT License see the LICENSE file for more details.

from dataclasses import dataclass

from sqlalchemy.orm import joinedload, lazyload

from indico.core.auth import multipass
from indico.modules.users import User
from indico.modules.users.models.affiliations import Affiliation
from indico.modules.users.util import log_user_update, search_affiliations
from indico.util.string import remove_accents, remove_non_alpha


_MAX_CANDIDATES = 5


@dataclass
class ReviewRow:
    user: User
    candidates: list[Affiliation]
    preselected_affiliation_id: int | None


def _unlinked_profiles():
    return User.query.options(lazyload('*')).filter(
        ~User.is_deleted,
        ~User.is_pending,
        ~User.is_system,
        User.affiliation_id.is_(None),
        User.affiliation.op('~')('[^[:space:]]'),
    )


def _is_locally_managed(user):
    return 'affiliation' not in user.synced_fields or not any(
        identity.provider == multipass.sync_provider.name for identity in user.identities
    )


def get_review_rows():
    users = _unlinked_profiles().options(joinedload(User._primary_email)).order_by(User.id)
    profiles = [user for user in users if _is_locally_managed(user)]
    by_text = {text: _find_candidates(text) for text in {user.affiliation for user in profiles}}

    rows = []
    for user in profiles:
        candidates, preselected_id = by_text[user.affiliation]
        rows.append(ReviewRow(user=user, candidates=candidates, preselected_affiliation_id=preselected_id))
    return rows


def _find_candidates(text):
    matches = search_affiliations(text)[:_MAX_CANDIDATES]
    preselected_id = matches[0].id if len(matches) == 1 and _is_exact_match(text, matches[0]) else None
    return matches, preselected_id


def _normalize_name(value):
    return remove_non_alpha(remove_accents(value).casefold())


def _is_exact_match(text, affiliation):
    normalized = _normalize_name(text)
    variants = (affiliation.name, *affiliation.alt_names, affiliation.code)
    return bool(normalized) and any(normalized == _normalize_name(variant) for variant in variants)


def apply_selections(selections):
    if not selections:
        return 0
    target_ids = {selection['affiliation_id'] for selection in selections.values()}
    targets = {
        target.id: target
        for target in (
            Affiliation.query
            .filter(~Affiliation.is_deleted, Affiliation.id.in_(target_ids))
            .order_by(Affiliation.id)
            .populate_existing()
            .with_for_update(read=True)
        )
    }
    profiles = {
        user.id: user
        for user in (
            _unlinked_profiles()
            .filter(User.id.in_(selections))
            .order_by(User.id)
            .populate_existing()
            .with_for_update(of=User)
        )
    }
    updated = 0
    for user_id, selection in selections.items():
        user = profiles.get(user_id)
        target = targets.get(selection['affiliation_id'])
        if not user or not target or user.affiliation != selection['before'] or not _is_locally_managed(user):
            continue
        changes = {'affiliation_link': (None, target)}
        if user.affiliation != target.name:
            changes['affiliation'] = (user.affiliation, target.name)
        user.affiliation_link = target
        user.affiliation = target.name
        log_user_update(user, changes)
        updated += 1
    return updated
