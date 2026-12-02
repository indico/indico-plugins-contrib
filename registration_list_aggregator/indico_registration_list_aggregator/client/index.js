// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import React from 'react';
import ReactDOM from 'react-dom';

import AllRegistrations from './AllRegistrations';

import 'react-virtualized/styles.css';

// Called from the Jinja templates (all_registrations.html, category_registrations.html) with the element to
// render into and the component's props: {dataUrl, columnsUrl, selectionUrl, multiEvent}
window.setupAllRegistrations = function setupAllRegistrations(elem, props) {
  ReactDOM.render(<AllRegistrations {...props} />, elem);
};
