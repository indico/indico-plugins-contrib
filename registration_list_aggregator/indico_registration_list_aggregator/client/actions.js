// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

// Helpers shared by the actions (check-in, moderation...) that reuse core's per-form registration list actions.

import _ from 'lodash';

import {indicoAxios} from 'indico/utils/axios';

/**
 * Run one of core's registration list actions on registrations from any number of forms.
 *
 * Core's actions only accept registrations of one form (others are silently ignored), so this sends one
 * request per form, all at the same time, and resolves when they're all done. The forms can belong to
 * different events (category page): each request goes to its own form's event.
 *
 * @param {Array} registrations - the rows to act on (they need `id`, `form_id` and `event_id`)
 * @param {Function} urlFunc - core's URL builder for the action, e.g. approveURL (from `indico-url:`)
 * @param {Object} fields - extra form fields to send, e.g. {flag: '1'}
 */
export function postPerForm(registrations, urlFunc, fields = {}) {
  const registrationsByForm = _.groupBy(registrations, 'form_id'); // {7: [...], 8: [...]}
  const requests = Object.entries(registrationsByForm).map(async ([formId, formRegistrations]) => {
    // all the registrations of a form are in the same event
    const url = urlFunc({event_id: formRegistrations[0].event_id, reg_form_id: formId});
    // core reads these as form fields, like a submitted HTML <form>: registration_id=1&registration_id=2&flag=1
    const data = new URLSearchParams();
    formRegistrations.forEach(r => data.append('registration_id', r.id));
    Object.entries(fields).forEach(([name, value]) => data.append(name, value));
    // forms built with WTForms (e.g. reject) check their own csrf_token field, not only the header axios sends
    data.append('csrf_token', document.getElementById('csrf-token').getAttribute('content'));
    const response = await indicoAxios.post(url, data);
    if (response.data.success !== true) {
      // e.g. a form that didn't validate: core answers 200 with the form again instead of doing the action
      throw new Error(`The action failed for registration form ${formId}`);
    }
  });
  return Promise.all(requests); // rejects if any form fails
}

/**
 * onClick for a Dropdown.Menu with disabled items: a click on a disabled item lands on the menu itself
 * (Semantic's CSS makes disabled items ignore the mouse), which would close the dropdown. Clicks on enabled
 * items have the item as target and still close it.
 */
export function keepOpenOnDisabledClick(evt) {
  if (evt.target === evt.currentTarget) {
    evt.stopPropagation();
  }
}
