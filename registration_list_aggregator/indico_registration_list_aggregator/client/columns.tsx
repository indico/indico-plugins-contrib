// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import _ from 'lodash';
import React from 'react';
import {Label} from 'semantic-ui-react';

import {Translate} from './i18n';
import {
  ColumnsData,
  DynamicColumn,
  FilterOption,
  FilterOptions,
  Query,
  Registration,
} from './types';

interface CellProps {
  cellData: any;
  rowData: Registration;
}

export interface TableColumn {
  key: string;
  label: string;
  width: number;
  flexGrow?: number;
  disableSort?: boolean;
  multiEventOnly?: boolean;
  filterCaptions?: string[] | null;
  cellRenderer?: (props: CellProps) => React.ReactNode;
}

interface MenuItem {
  key: string;
  label: string;
  formTitle?: string | null;
}

export interface MenuGroup {
  id: string;
  header: string | null;
  items: MenuItem[];
}

export interface FilterMenu {
  key: string;
  text: string;
  options: FilterOption[];
}

const dateCell = ({cellData, rowData}: CellProps) =>
  cellData
    ? new Intl.DateTimeFormat(document.documentElement.dataset.canonicalLocale, {
        dateStyle: 'medium',
        timeStyle: 'short',
        timeZone: rowData.timezone,
      }).format(new Date(cellData))
    : '-';
const yesNo = ({cellData}: CellProps) =>
  cellData ? Translate.string('Yes') : Translate.string('No');

const COLUMNS: TableColumn[] = [
  {
    key: 'friendly_id',
    label: Translate.string('ID'),
    width: 60,
    cellRenderer: ({cellData}) => `#${cellData}`,
  },
  {
    key: 'full_name',
    label: Translate.string('Name'),
    width: 200,
    flexGrow: 1,
    cellRenderer: ({cellData, rowData}) => (
      <a href={rowData.details_url} target="_blank" rel="noopener noreferrer">
        {cellData}
      </a>
    ),
  },
  {key: 'email', label: Translate.string('Email'), width: 200, flexGrow: 1},
  {
    key: 'event_title',
    label: Translate.string('Event'),
    width: 200,
    flexGrow: 1,
    multiEventOnly: true,
    cellRenderer: ({cellData, rowData}) => <a href={rowData.event_url}>{cellData}</a>,
  },
  {
    key: 'form_title',
    label: Translate.string('Registration form'),
    width: 200,
    flexGrow: 1,
    cellRenderer: ({cellData, rowData}) => <a href={rowData.form_url}>{cellData}</a>,
  },
  {
    key: 'registration_date',
    label: Translate.string('Registration date'),
    width: 180,
    cellRenderer: dateCell,
  },
  {
    key: 'modification_date',
    label: Translate.string('Modification date'),
    width: 180,
    cellRenderer: dateCell,
  },
  {key: 'state', label: Translate.string('State'), width: 120},
  {
    key: 'checked_in',
    label: Translate.string('Checked in'),
    width: 100,
    cellRenderer: yesNo,
  },
  {
    key: 'tags',
    label: Translate.string('Tags'),
    width: 200,
    flexGrow: 1,
    disableSort: true,
    cellRenderer: ({rowData}) =>
      rowData.tags.map(tag => (
        <Label key={tag.title} color={tag.color}>
          {tag.title}
        </Label>
      )),
  },
  {key: 'price', label: Translate.string('Price'), width: 100, disableSort: true},
  {key: 'created_by', label: Translate.string('Created by'), width: 160, flexGrow: 1},
  {
    key: 'checked_in_date',
    label: Translate.string('Check-in date'),
    width: 180,
    cellRenderer: dateCell,
  },
  {
    key: 'payment_date',
    label: Translate.string('Payment date'),
    width: 180,
    cellRenderer: dateCell,
  },
  {key: 'visibility', label: Translate.string('Visibility'), width: 140, disableSort: true},
  {key: 'consent_to_publish', label: Translate.string('Consent to publish'), width: 140},
  {
    key: 'participant_hidden',
    label: Translate.string('Participant hidden'),
    width: 100,
    cellRenderer: yesNo,
  },
  {
    key: 'receipts_count',
    label: Translate.string('Has documents'),
    width: 100,
    cellRenderer: ({cellData}) =>
      cellData ? Translate.string('Yes ({count})', {count: cellData}) : Translate.string('No'),
  },
];

export const DEFAULT_COLUMNS = [
  'friendly_id',
  'full_name',
  'email',
  'event_title',
  'form_title',
  'registration_date',
  'modification_date',
  'state',
  'checked_in',
  'tags',
];

export const FIXED_COLUMNS = ['friendly_id', 'full_name', 'event_title', 'form_title'];

const GROUP_HEADERS: Record<string, string> = {
  general: Translate.string('General'),
  personal_data: Translate.string('Personal data'),
  custom: Translate.string('Custom fields'),
  other: Translate.string('Other'),
};

function buildMenuGroups(
  staticColumns: TableColumn[],
  dynamicColumns: DynamicColumn[],
  multiEvent: boolean
): MenuGroup[] {
  const groups: MenuGroup[] = [
    {
      id: 'general',
      header: GROUP_HEADERS.general,
      items: staticColumns.map(({key, label}) => ({key, label})),
    },
  ];
  for (const column of dynamicColumns) {
    let id: string, header: string | null;
    if (column.group !== 'form') {
      [id, header] = [column.group, GROUP_HEADERS[column.group]];
    } else if (multiEvent) {
      [id, header] = [`event-${column.event_id}`, column.event_title];
    } else {
      [id, header] = [`form-${column.form_id}`, column.form_title];
    }
    let group = groups.find(g => g.id === id);
    if (!group) {
      group = {id, header, items: []};
      groups.push(group);
    }
    group.items.push({key: column.key, label: column.label, formTitle: column.form_title});
  }
  if (multiEvent) {
    groups.filter(g => g.id.startsWith('event-')).forEach(sortEventGroup);
  }
  return groups;
}

const collator = new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'});

function sortEventGroup(group: MenuGroup) {
  const counts = _.countBy(group.items, 'label');
  group.items.forEach(item => {
    if (counts[item.label] > 1) {
      item.label = `${item.label} (${item.formTitle})`;
    }
  });
  group.items.sort((a, b) => collator.compare(a.label, b.label));
}

function formName(
  {form_title: formTitle, event_title: eventTitle}: {form_title: string; event_title: string},
  multiEvent: boolean
) {
  return multiEvent ? `${formTitle} – ${eventTitle}` : formTitle;
}

function buildFilterMenus(
  filterOptions: FilterOptions,
  columns: TableColumn[],
  multiEvent: boolean
): FilterMenu[] {
  const {events, forms, states, consents, tags} = filterOptions;
  const yesNoOptions = [
    {value: 'yes', text: Translate.string('Yes')},
    {value: 'no', text: Translate.string('No')},
  ];
  const menus = [
    {
      key: 'form',
      text: Translate.string('Registration form'),
      options: forms.map(form => ({value: form.value, text: formName(form, multiEvent)})),
    },
    {key: 'state', text: Translate.string('State'), options: states},
    {key: 'checked_in', text: Translate.string('Checked in'), options: yesNoOptions},
    {key: 'consent_to_publish', text: Translate.string('Consent to publish'), options: consents},
    {
      key: 'participant_hidden',
      text: Translate.string('Participant hidden'),
      options: yesNoOptions,
    },
    {key: 'tags_present', text: Translate.string('Has tags'), options: tags},
    {key: 'tags_absent', text: Translate.string('Does not have tags'), options: tags},
    {key: 'receipts', text: Translate.string('Has documents'), options: yesNoOptions},
    ...columns
      .filter(column => column.filterCaptions)
      .map(({key, label, filterCaptions}) => ({
        key,
        text: label,
        options: filterCaptions.map(caption => ({value: caption, text: caption})),
      })),
  ];
  if (multiEvent) {
    menus.push({key: 'event', text: Translate.string('Event'), options: events});
  }
  return menus;
}

export function buildColumns(
  {dynamic_columns: dynamicColumns, filter_options: filterOptions}: ColumnsData,
  multiEvent: boolean
) {
  const staticColumns = COLUMNS.filter(column => multiEvent || !column.multiEventOnly).map(
    ({multiEventOnly, ...column}) => column
  );
  const columns: TableColumn[] = [
    ...staticColumns,
    ...dynamicColumns.map(column => ({
      key: column.key,
      filterCaptions: column.filter_options,
      label: column.form_title ? `${column.label} (${formName(column, multiEvent)})` : column.label,
      width: 160,
      flexGrow: 1,
      disableSort: true,
    })),
  ];
  return {
    columns,
    menuGroups: buildMenuGroups(staticColumns, dynamicColumns, multiEvent),
    filterMenus: buildFilterMenus(filterOptions, columns, multiEvent),
  };
}

export function filterArgs(filters: Query['filters']) {
  return Object.entries(filters).flatMap(([key, selected]) =>
    Object.keys(selected).map(value => `${key}=${value}`)
  );
}
