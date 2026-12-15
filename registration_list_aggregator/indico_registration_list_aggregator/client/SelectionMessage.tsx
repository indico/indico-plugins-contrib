// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import React from 'react';

import {Param, Plural, Singular} from 'indico/react/i18n';

import {PluralTranslate, Translate} from './i18n';

import './AllRegistrations.module.scss';

interface SelectionMessageProps {
  pageSize: number;
  total: number;
  allSelected: boolean;
  onSelectPage: () => void;
  onSelectAll: () => void;
}

function SelectionLink({onClick, children}: {onClick: () => void; children: React.ReactNode}) {
  return (
    <a
      href="#"
      onClick={evt => {
        evt.preventDefault();
        onClick();
      }}
    >
      {children}
    </a>
  );
}

export default function SelectionMessage({
  pageSize,
  total,
  allSelected,
  onSelectPage,
  onSelectAll,
}: SelectionMessageProps) {
  return (
    <div styleName="selection-message">
      {allSelected ? (
        <>
          <PluralTranslate count={total}>
            <Singular>
              All <Param name="count" value={total} /> registration is selected.
            </Singular>
            <Plural>
              All <Param name="count" value={total} /> registrations are selected.
            </Plural>
          </PluralTranslate>{' '}
          <SelectionLink onClick={onSelectPage}>
            <Translate>Select only the current page.</Translate>
          </SelectionLink>
        </>
      ) : (
        <>
          <PluralTranslate count={total}>
            <Singular>
              Only <Param name="selected" value={pageSize} /> out of{' '}
              <Param name="count" value={total} /> registration is selected.
            </Singular>
            <Plural>
              Only <Param name="selected" value={pageSize} /> out of{' '}
              <Param name="count" value={total} /> registrations are selected.
            </Plural>
          </PluralTranslate>{' '}
          <SelectionLink onClick={onSelectAll}>
            <PluralTranslate count={total}>
              <Singular>
                Select all <Param name="count" value={total} /> registration.
              </Singular>
              <Plural>
                Select all <Param name="count" value={total} /> registrations.
              </Plural>
            </PluralTranslate>
          </SelectionLink>
        </>
      )}
    </div>
  );
}
