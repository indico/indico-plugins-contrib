// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import {registerPluginComponent} from 'indico/utils/plugins';

import ProfileAffiliationReview from './ProfileAffiliationReview';

registerPluginComponent(
  'profile_affiliation_review',
  'affiliation-dashboard-extra-actions',
  ProfileAffiliationReview
);
