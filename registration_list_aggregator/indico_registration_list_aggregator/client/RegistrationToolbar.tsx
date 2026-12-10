// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import React from 'react';
import {Checkbox, Dropdown, Loader} from 'semantic-ui-react';

import {ListFilter} from 'indico/react/components';
import {Param, Plural, Singular} from 'indico/react/i18n';

import {FilterMenu, FIXED_COLUMNS, MenuGroup} from './columns';
import {PluralTranslate, Translate} from './i18n';
import {Query} from './types';

import './AllRegistrations.module.scss';

interface RegistrationToolbarProps {
  menuGroups: MenuGroup[];
  visibleColumns: string[];
  onToggleColumn: (key: string) => void;
  actions: React.ReactNode;
  selectedCount: number;
  showLoader: boolean;
  filterMenus: FilterMenu[];
  filters: Query['filters'];
  onChangeFilters: (filters: Query['filters']) => void;
  searchText: string;
  onChangeSearchText: (searchText: string) => void;
}

export default function RegistrationToolbar({
  menuGroups,
  visibleColumns,
  onToggleColumn,
  actions,
  selectedCount,
  showLoader,
  filterMenus,
  filters,
  onChangeFilters,
  searchText,
  onChangeSearchText,
}: RegistrationToolbarProps) {
  return (
    <div styleName="toolbar">
      <div styleName="toolbar-left">
        <Dropdown text={Translate.string('Columns')} button scrolling>
          <Dropdown.Menu onClick={(evt: React.MouseEvent) => evt.stopPropagation()}>
            {menuGroups.map((group, index) => (
              <React.Fragment key={group.id}>
                {index > 0 && <Dropdown.Divider />}
                <Dropdown.Header content={group.header} />
                {group.items
                  .filter(({key}) => !FIXED_COLUMNS.includes(key))
                  .map(({key, label}) => (
                    <Dropdown.Item key={key} onClick={() => onToggleColumn(key)}>
                      <Checkbox label={label} checked={visibleColumns.includes(key)} />
                    </Dropdown.Item>
                  ))}
              </React.Fragment>
            ))}
          </Dropdown.Menu>
        </Dropdown>
        {actions}
        {selectedCount > 0 && (
          <span>
            <PluralTranslate count={selectedCount}>
              <Singular>
                <Param name="count" value={selectedCount} /> registration selected
              </Singular>
              <Plural>
                <Param name="count" value={selectedCount} /> registrations selected
              </Plural>
            </PluralTranslate>
          </span>
        )}
        {showLoader && <Loader active inline size="tiny" styleName="delayed-loader" />}
      </div>
      <ListFilter
        list={[]}
        filterOptions={filterMenus}
        filters={filters}
        onChangeFilters={onChangeFilters}
        searchText={searchText}
        onChangeSearchText={onChangeSearchText}
      />
    </div>
  );
}
