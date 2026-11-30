// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import _ from 'lodash';
import PropTypes from 'prop-types';
import React, {useMemo, useState} from 'react';
import {AutoSizer, Column, SortDirection, Table, WindowScroller} from 'react-virtualized';
import {Button, Checkbox, Dropdown, Loader} from 'semantic-ui-react';

import {ListFilter} from 'indico/react/components';
import {useIndicoAxios} from 'indico/react/hooks';

import CheckInAction from './CheckInAction';
import {PluralTranslate, Translate} from './i18n';
import ModerationAction from './ModerationAction';

// Columns whose displayed value can't be sorted on directly
const SORT_FIELDS = {
  registration_date: 'submitted_dt', // "Nov 24, 2026" sorts alphabetically, the ISO timestamp sorts in time order
  modification_date: 'modified_dt',
  checked_in_date: 'checked_in_dt',
  payment_date: 'payment_dt',
  price: 'price_value', // "€10.00" vs "€9.00" sorts wrong as text, the number sorts correctly
};

// Cell renderers shared by several columns
const orDash = ({cellData}) => cellData || '-';
const yesNo = ({cellData}) => (cellData ? Translate.string('Yes') : Translate.string('No'));

// Every column the table can show. `key` is the field in each registration object (see lists.py),
// the rest are passed as-is to react-virtualized's <Column>.
const COLUMNS = [
  {
    key: 'friendly_id',
    label: Translate.string('ID'),
    width: 60,
    cellRenderer: ({cellData}) => `#${cellData}`,
  },
  {key: 'full_name', label: Translate.string('Name'), width: 200, flexGrow: 1},
  {key: 'email', label: Translate.string('Email'), width: 200, flexGrow: 1},
  {
    key: 'event_title',
    label: Translate.string('Event'),
    width: 200,
    flexGrow: 1,
    multiEventOnly: true, // only on the category page; on an event's page it would be the same in every row
    cellRenderer: ({cellData, rowData}) => <a href={rowData.event_url}>{cellData}</a>,
  },
  {
    key: 'form_title',
    label: Translate.string('Registration form'),
    width: 200,
    flexGrow: 1,
    cellRenderer: ({cellData, rowData}) => <a href={rowData.form_url}>{cellData}</a>,
  },
  {key: 'registration_date', label: Translate.string('Registration date'), width: 180},
  {
    key: 'modification_date',
    label: Translate.string('Modification date'),
    width: 180,
    cellRenderer: orDash,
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
    disableSort: true, // a list of tags has no obvious order to sort by
    cellRenderer: ({cellData}) =>
      cellData.map(tag => (
        <span key={tag.title} className={`ui label ${tag.color}`}>
          {tag.title}
        </span>
      )),
  },
  {key: 'price', label: Translate.string('Price'), width: 100},
  {key: 'created_by', label: Translate.string('Created by'), width: 160, flexGrow: 1},
  {
    key: 'checked_in_date',
    label: Translate.string('Check-in date'),
    width: 180,
    cellRenderer: orDash,
  },
  {key: 'payment_date', label: Translate.string('Payment date'), width: 180, cellRenderer: orDash},
  {key: 'visibility', label: Translate.string('Visibility'), width: 140},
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
      cellData ? `${Translate.string('Yes')} (${cellData})` : Translate.string('No'),
  },
];

// Shown when the page opens; the others can be switched on from the Columns menu
const DEFAULT_COLUMNS = [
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

// Can't be hidden: together they identify a registration. The ID is only unique within its form (and the form
// within its event), so they are needed next to it, and the name says who it is at a glance.
const FIXED_COLUMNS = ['friendly_id', 'full_name', 'event_title', 'form_title'];

// Headers of the column groups in the Columns menu; each form's own columns are under the form's title
// (on the category page, under the event's title)
const GROUP_HEADERS = {
  general: Translate.string('General'),
  personal_data: Translate.string('Personal data'),
  custom: Translate.string('Custom fields'),
  other: Translate.string('Other'),
};

// Groups the columns for the Columns menu, e.g. [{id: 'general', header: 'General', items: [{key, label}, ...]}, ...]
// The server already sends the columns in group order (and a category's forms event by event).
function buildMenuGroups(staticColumns, dynamicColumns, multiEvent) {
  const groups = [
    {
      id: 'general',
      header: GROUP_HEADERS.general,
      items: staticColumns.map(({key, label}) => ({key, label})),
    },
  ];
  for (const column of dynamicColumns) {
    let id, header;
    if (column.group !== 'form') {
      [id, header] = [column.group, GROUP_HEADERS[column.group]];
    } else if (multiEvent) {
      // a category has many forms, so one group per event instead of one per form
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

// An event's group mixes the columns of all its forms, so it's sorted by label: the same field in several forms
// (without an internal name, so separate columns) ends up together, with the form's title to tell them apart,
// e.g. "Arrival (Registration)", "Arrival (Workshop)". Unique labels are left as they are.
function sortEventGroup(group) {
  const counts = _.countBy(group.items, 'label'); // {Arrival: 2, Diet: 1}
  group.items.forEach(item => {
    if (counts[item.label] > 1) {
      item.label = `${item.label} (${item.formTitle})`;
    }
  });
  group.items.sort((a, b) => a.label.localeCompare(b.label, undefined, {sensitivity: 'base'}));
}

// The form's title, plus its event's on the category page: form titles (e.g. "Registration") repeat across events
function formName({form_title: formTitle, event_title: eventTitle}, multiEvent) {
  return multiEvent ? `${formTitle} – ${eventTitle}` : formTitle;
}

// The filters of core's ListFilter: `options` are the choices in the filter's menu and `isMatch(r, selected)` says
// if a registration passes when those options (their values) are selected. ListFilter shows the filters sorted by
// name, so the order here doesn't matter.
function buildFilters(registrations, columns, multiEvent) {
  const tags = tagOptions(registrations);
  const filters = [
    valueFilter(
      'form',
      Translate.string('Registration form'),
      registrations,
      r => r.form_id,
      r => formName(r, multiEvent)
    ),
    valueFilter('state', Translate.string('State'), registrations, r => r.state),
    yesNoFilter('checked_in', Translate.string('Checked in'), r => r.checked_in),
    valueFilter(
      'consent_to_publish',
      Translate.string('Consent to publish'),
      registrations,
      r => r.consent_to_publish
    ),
    yesNoFilter(
      'participant_hidden',
      Translate.string('Participant hidden'),
      r => r.participant_hidden
    ),
    {
      key: 'tags_present',
      text: Translate.string('Has tags'),
      options: tags,
      isMatch: (r, selected) => hasTag(r, selected), // any of the selected tags
    },
    {
      key: 'tags_absent',
      text: Translate.string('Does not have tags'),
      options: tags,
      isMatch: (r, selected) => !hasTag(r, selected), // none of the selected tags
    },
    yesNoFilter('receipts', Translate.string('Has documents'), r => r.receipts_count > 0),
    // one per form field that can be filtered (choices, checkboxes, country...)
    ...columns.filter(column => column.filterOptions).map(fieldFilter),
  ];
  if (multiEvent) {
    filters.push(
      valueFilter(
        'event',
        Translate.string('Event'),
        registrations,
        r => r.event_id,
        r => r.event_title
      )
    );
  }
  return filters;
}

// A filter with one option per value found in the list, e.g. one per registration form. The option's text is
// the value itself unless `getText` gives another one (e.g. the form's title for its id).
function valueFilter(key, text, registrations, getValue, getText = getValue) {
  // a Map keeps one entry per value, in the order they first appear; values are strings in ListFilter
  const options = new Map(registrations.map(r => [String(getValue(r)), getText(r)]));
  return {
    key,
    text,
    options: [...options].map(([value, optionText]) => ({value, text: optionText})),
    isMatch: (r, selected) => selected.includes(String(getValue(r))),
  };
}

// A filter with Yes/No options, e.g. "Checked in"
function yesNoFilter(key, text, isYes) {
  return {
    key,
    text,
    options: [
      {value: 'yes', text: Translate.string('Yes')},
      {value: 'no', text: Translate.string('No')},
    ],
    isMatch: (r, selected) => selected.includes(isYes(r) ? 'yes' : 'no'),
  };
}

// A filter for a form field column with options; the server merges them across forms by caption
function fieldFilter({key, label, filterOptions}) {
  return {
    key,
    text: label,
    options: filterOptions.map(caption => ({value: caption, text: caption})),
    // the server sends the captions the registrant selected, e.g. ['Portugal'] (or nothing if unanswered)
    isMatch: (r, selected) =>
      (r.field_choices[key] || []).some(caption => selected.includes(caption)),
  };
}

// One option per tag used in the list, with the tag's color shown as a dot
function tagOptions(registrations) {
  const tags = new Map(registrations.flatMap(r => r.tags).map(tag => [tag.title, tag.color]));
  return [...tags].map(([title, color]) => ({value: title, text: title, color}));
}

function hasTag(r, titles) {
  return r.tags.some(tag => titles.includes(tag.title));
}

function compareValues(a, b) {
  // empty cells first, so a number column with unanswered rows never compares '' with a number
  if (a === '' || b === '') {
    return (b === '') - (a === '');
  }
  // a column can mix numbers and text when fields of different events share an internal name; `5 - 'two'`
  // is NaN, which breaks sorting, so numbers go first and text after (each still sorted among themselves)
  if (typeof a !== typeof b) {
    return typeof a === 'number' ? -1 : 1;
  }
  if (typeof a === 'string') {
    return a.localeCompare(b, undefined, {sensitivity: 'base'}); // case-insensitive
  }
  return a - b; // numbers, and booleans (true - false === 1)
}

// The page: it is rendered without data, so it appears right away, and the rows are loaded from `dataUrl`
// afterwards (on a big category building them takes a few seconds). The same URL reloads them after an action.
export default function AllRegistrations({dataUrl, multiEvent}) {
  // `lastData` keeps the previous rows while a reload runs, so the list (with its sort, filters, selection and
  // columns) stays on screen instead of being replaced by the loader after every action
  const {lastData, error, reFetch} = useIndicoAxios(dataUrl);

  // for the actions: they wait for it, so their spinner only stops once the rows are fresh
  const reload = async () => {
    try {
      await reFetch();
    } catch {
      // the hook already shows the error dialog; the list keeps the previous rows
    }
  };

  if (!lastData) {
    // first load; if it failed, the hook showed the error and there is nothing to show
    return error ? null : <Loader active inline="centered" style={{marginTop: '3em'}} />;
  }
  return (
    <RegistrationList
      registrations={lastData.registrations}
      dynamicColumns={lastData.dynamic_columns}
      multiEvent={multiEvent}
      onReload={reload}
    />
  );
}

AllRegistrations.propTypes = {
  dataUrl: PropTypes.string.isRequired, // where the rows are loaded (and reloaded after an action) from
  multiEvent: PropTypes.bool, // true on the category page: rows from several events
};

AllRegistrations.defaultProps = {
  multiEvent: false,
};

// The toolbar and the table, for the rows loaded by AllRegistrations
function RegistrationList({registrations, dynamicColumns, multiEvent, onReload}) {
  // useMemo(fn, deps) runs fn on the first render and then only when something in deps changes; otherwise it
  // returns the previous result. Toggling a column or sorting re-renders this component, and without it the
  // columns, the filters and the sorted list (5000 rows) would all be rebuilt every time.

  // the fixed columns, without the Event one on an event's page
  const staticColumns = useMemo(
    () =>
      COLUMNS.filter(column => multiEvent || !column.multiEventOnly).map(
        ({multiEventOnly, ...column}) => column // `multiEventOnly` isn't a prop of <Column>
      ),
    [multiEvent]
  );
  // the fixed columns + the form field and plugin columns, which come from the server
  const columns = useMemo(
    () => [
      ...staticColumns,
      ...dynamicColumns.map(column => ({
        key: column.key,
        filterOptions: column.filter_options,
        // in the menu the form's header says which form it is from, in the table the label has to
        label: column.form_title
          ? `${column.label} (${formName(column, multiEvent)})`
          : column.label,
        width: 160,
        flexGrow: 1,
      })),
    ],
    [staticColumns, dynamicColumns, multiEvent]
  );
  const menuGroups = useMemo(
    () => buildMenuGroups(staticColumns, dynamicColumns, multiEvent),
    [staticColumns, dynamicColumns, multiEvent]
  );
  const [sortBy, setSortBy] = useState('friendly_id');
  const [sortDirection, setSortDirection] = useState(SortDirection.ASC);
  const [visibleColumns, setVisibleColumns] = useState(DEFAULT_COLUMNS);
  const [filteredIds, setFilteredIds] = useState(null); // Set of ids that pass the filters, null = not filtered yet
  const [selectedIds, setSelectedIds] = useState(new Set());

  const filters = useMemo(
    () => buildFilters(registrations, columns, multiEvent),
    [registrations, columns, multiEvent]
  );

  // filter, then sort; only redone when the filters or the sort change, not when a column is toggled
  const sortedRegistrations = useMemo(() => {
    const filteredRegistrations = filteredIds
      ? registrations.filter(r => filteredIds.has(r.id))
      : registrations;
    const sortField = SORT_FIELDS[sortBy] || sortBy;
    const direction = sortDirection === SortDirection.DESC ? -1 : 1;
    return [...filteredRegistrations].sort(
      (a, b) =>
        // form field/plugin columns are missing from rows without a value (see lists.py): sort them as empty
        direction * compareValues(a[sortField] ?? '', b[sortField] ?? '') ||
        // tie (e.g. same state): keep a predictable order instead of the database order
        a.friendly_id - b.friendly_id
    );
  }, [registrations, filteredIds, sortBy, sortDirection]);

  const handleSort = ({sortBy: newSortBy, sortDirection: newSortDirection}) => {
    setSortBy(newSortBy);
    setSortDirection(newSortDirection);
  };

  // Only rows that are currently shown count as selected: rows hidden by a filter are never acted on,
  // even if they were ticked before the filter was applied.
  const selectedRegistrations = useMemo(
    () => sortedRegistrations.filter(r => selectedIds.has(r.id)),
    [sortedRegistrations, selectedIds]
  );
  const allSelected =
    sortedRegistrations.length > 0 && selectedRegistrations.length === sortedRegistrations.length;

  // Same rule as core's list: offer moderation only if a form is moderated or someone is still pending (e.g.
  // moderation was switched off later). Checked on all registrations, not the selection, so the button
  // doesn't appear and disappear while ticking rows.
  const showModeration = useMemo(
    () => registrations.some(r => r.form_moderation_enabled || r.state_name === 'pending'),
    [registrations]
  );
  // only on an event's page: check-in happens at one event's venue, not across a category
  const showCheckIn = !multiEvent;

  const toggleRow = id => {
    const newSelectedIds = new Set(selectedIds); // a new Set, so React sees the state changed
    if (newSelectedIds.has(id)) {
      newSelectedIds.delete(id);
    } else {
      newSelectedIds.add(id);
    }
    setSelectedIds(newSelectedIds);
  };

  // the header checkbox: select every shown row, or clear the selection if they are all selected already
  const toggleAll = () => {
    setSelectedIds(allSelected ? new Set() : new Set(sortedRegistrations.map(r => r.id)));
  };

  const toggleColumn = key => {
    setVisibleColumns(
      visibleColumns.includes(key)
        ? visibleColumns.filter(visibleKey => visibleKey !== key) // hide it
        : [...visibleColumns, key] // show it
    );
  };

  return (
    <>
      <div className="all-registrations-toolbar">
        <div className="all-registrations-toolbar-left">
          <Dropdown text={Translate.string('Columns')} button scrolling>
            {/* stopping clicks here keeps the menu open, so several columns can be toggled and clicking a
              header or divider doesn't close it either */}
            <Dropdown.Menu onClick={e => e.stopPropagation()}>
              {menuGroups.map((group, index) => (
                <React.Fragment key={group.id}>
                  {index > 0 && <Dropdown.Divider />}
                  <Dropdown.Header content={group.header} />
                  {group.items
                    .filter(({key}) => !FIXED_COLUMNS.includes(key))
                    .map(({key, label}) => (
                      <Dropdown.Item key={key} onClick={() => toggleColumn(key)}>
                        <Checkbox label={label} checked={visibleColumns.includes(key)} />
                      </Dropdown.Item>
                    ))}
                </React.Fragment>
              ))}
            </Dropdown.Menu>
          </Dropdown>
          {/* one joined bar of buttons, like the group core's registration list puts these two in; left out
            when it would be empty, otherwise the toolbar adds a gap for it */}
          {(showCheckIn || showModeration) && (
            <Button.Group>
              {showCheckIn && (
                <CheckInAction selectedRegistrations={selectedRegistrations} onDone={onReload} />
              )}
              {showModeration && (
                <ModerationAction selectedRegistrations={selectedRegistrations} onDone={onReload} />
              )}
            </Button.Group>
          )}
          {selectedRegistrations.length > 0 && (
            <span>
              {PluralTranslate.string(
                '{count} registration selected',
                '{count} registrations selected',
                selectedRegistrations.length,
                {count: selectedRegistrations.length}
              )}
            </span>
          )}
        </div>
        <ListFilter
          list={registrations}
          filterOptions={filters}
          onChangeList={setFilteredIds}
          searchableId={r => r.friendly_id}
          searchableFields={r => [r.full_name, r.email]}
        />
      </div>
      <WindowScroller>
        {({height, isScrolling, onChildScroll, scrollTop}) => (
          <AutoSizer disableHeight>
            {({width}) => (
              <Table
                autoHeight
                className="all-registrations-table"
                width={width}
                height={height}
                isScrolling={isScrolling}
                onScroll={onChildScroll}
                scrollTop={scrollTop}
                headerHeight={40}
                rowHeight={32}
                rowCount={sortedRegistrations.length}
                rowGetter={({index}) => sortedRegistrations[index]}
                sort={handleSort}
                sortBy={sortBy}
                sortDirection={sortDirection}
                // not used by Table itself: a new Set here makes it redraw the rows, so the checkboxes update
                selectedIds={selectedIds}
              >
                <Column
                  dataKey="selected"
                  width={40}
                  flexShrink={0}
                  disableSort
                  headerRenderer={() => (
                    <Checkbox
                      checked={allSelected}
                      indeterminate={!allSelected && selectedRegistrations.length > 0}
                      onChange={toggleAll}
                    />
                  )}
                  cellRenderer={({rowData}) => (
                    <Checkbox
                      checked={selectedIds.has(rowData.id)}
                      onChange={() => toggleRow(rowData.id)}
                    />
                  )}
                />
                {columns
                  .filter(({key}) => visibleColumns.includes(key))
                  .map(({key, filterOptions, ...columnProps}) => (
                    <Column key={key} dataKey={key} {...columnProps} />
                  ))}
              </Table>
            )}
          </AutoSizer>
        )}
      </WindowScroller>
    </>
  );
}

RegistrationList.propTypes = {
  registrations: PropTypes.arrayOf(PropTypes.object).isRequired,
  multiEvent: PropTypes.bool.isRequired,
  onReload: PropTypes.func.isRequired, // fetches the rows again (after an action)
  dynamicColumns: PropTypes.arrayOf(
    PropTypes.shape({
      key: PropTypes.string.isRequired,
      label: PropTypes.string.isRequired,
      group: PropTypes.oneOf(['personal_data', 'custom', 'form', 'other']).isRequired,
      form_id: PropTypes.number, // only for the 'form' group
      form_title: PropTypes.string,
      event_title: PropTypes.string, // the form's event, also only for the 'form' group
      filter_options: PropTypes.arrayOf(PropTypes.string), // only for filterable fields
    })
  ).isRequired,
};
