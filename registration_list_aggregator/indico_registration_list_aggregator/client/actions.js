// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import _ from 'lodash';

import {indicoAxios} from 'indico/utils/axios';

export function postPerForm(registrations, urlFunc, fields = {}) {
  const registrationsByForm = _.groupBy(registrations, 'form_id');
  const requests = Object.entries(registrationsByForm).map(async ([formId, formRegistrations]) => {
    const url = urlFunc({event_id: formRegistrations[0].event_id, reg_form_id: formId});
    const data = new URLSearchParams();
    formRegistrations.forEach(r => data.append('registration_id', r.id));
    Object.entries(fields).forEach(([name, value]) => data.append(name, value));
    // WTForms-based actions (reject) check the form's own csrf_token field
    data.append('csrf_token', document.getElementById('csrf-token').getAttribute('content'));
    const response = await indicoAxios.post(url, data);
    if (response.data.success !== true) {
      throw new Error(`The action failed for registration form ${formId}`);
    }
  });

  return Promise.all(requests);
}

// clicks on disabled items land on the menu itself and would close the dropdown
export function keepOpenOnDisabledClick(evt) {
  if (evt.target === evt.currentTarget) {
    evt.stopPropagation();
  }
}
