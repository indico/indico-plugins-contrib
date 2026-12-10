// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

// clicks on disabled items land on the menu itself and would close the dropdown
export function keepOpenOnDisabledClick(evt: React.MouseEvent) {
  if (evt.target === evt.currentTarget) {
    evt.stopPropagation();
  }
}
