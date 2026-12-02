// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import _ from 'lodash';
import PropTypes from 'prop-types';
import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {AutoSizer, Column, SortDirection, Table, WindowScroller} from 'react-virtualized';
import {Button, Checkbox, Dropdown, Icon, Loader, Pagination} from 'semantic-ui-react';

import {ListFilter} from 'indico/react/components';
import {useIndicoAxios} from 'indico/react/hooks';
import {Param, Plural, Singular} from 'indico/react/i18n';
import {handleAxiosError, indicoAxios} from 'indico/utils/axios';

import CheckInAction from './CheckInAction';
import {PluralTranslate, Translate} from './i18n';
import ModerationAction from './ModerationAction';

import './AllRegistrations.module.scss';

const dateCell = ({cellData, rowData}) =>
  cellData
    ? new Intl.DateTimeFormat(document.documentElement.dataset.canonicalLocale, {
        dateStyle: 'medium',
        timeStyle: 'short',
        timeZone: rowData.timezone,
      }).format(new Date(cellData))
    : '-';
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
    cellRenderer: ({cellData}) =>
      cellData.map(tag => (
        <span key={tag.title} className={`ui label ${tag.color}`}>
          {tag.title}
        </span>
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

const FIXED_COLUMNS = ['friendly_id', 'full_name', 'event_title', 'form_title'];

// Headers of the column groups in the Columns menu; each form's own columns are under the form's title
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

// sorts text like people expect: ignoring case, and "Session 2" before "Session 10"
const collator = new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'});

// An event's group mixes the columns of all its forms, so it's sorted by label: the same field in several forms
// (without an internal name, so separate columns) ends up together, with the form's title to tell them apart,
// e.g. "Arrival (Registration)", "Arrival (Workshop)". Unique labels are left as they are.
function sortEventGroup(group) {
  const counts = _.countBy(group.items, 'label');
  group.items.forEach(item => {
    if (counts[item.label] > 1) {
      item.label = `${item.label} (${item.formTitle})`;
    }
  });
  group.items.sort((a, b) => collator.compare(a.label, b.label));
}

function formName({form_title: formTitle, event_title: eventTitle}, multiEvent) {
  return multiEvent ? `${formTitle} – ${eventTitle}` : formTitle;
}

// The menus of core's ListFilter: one per filter, with the options to pick from. The server does the filtering
// (lists.py, `_get_filter_criteria`), so the keys and option values here are what it receives. ListFilter shows
// the menus sorted by name, so the order here doesn't matter.
// `filterOptions` comes from the server: the values found in the whole list, e.g. {states: [{value, text}], ...}
function buildFilterMenus(filterOptions, columns, multiEvent) {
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
    // one per form field that can be filtered (choices, checkboxes, country...); the server merges the
    // options of the fields sharing the column by caption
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

// ListFilter's selected options, {state: {complete: ..., pending: ...}, ...}, as the query args the server reads:
// one `filter=<key>=<value>` per selected option, e.g. ['state=complete', 'state=pending']
function filterArgs(filters) {
  return Object.entries(filters).flatMap(([key, selected]) =>
    Object.keys(selected).map(value => `${key}=${value}`)
  );
}

const PAGE_SIZES = [25, 50, 100, 200];

const NO_SELECTION = {ids: new Set(), all: null};

// The page: it is rendered without data, so it appears right away. Then it loads the columns and filter options
// from `columnsUrl` (once: they don't change with the page or the filters) and one page of rows from `dataUrl`.
// Both are loaded again after an action.
export default function AllRegistrations({dataUrl, columnsUrl, selectionUrl, multiEvent}) {
  // What the server is asked for: `filters` is what ListFilter shows as selected ({state: {complete: ...}, ...})
  // and `search` the text of the search box (once the user stopped typing).
  const [query, setQuery] = useState({
    filters: {},
    search: '',
    sortBy: 'friendly_id',
    sortDirection: SortDirection.ASC,
    page: 1,
    perPage: 50,
  });
  const [searchText, setSearchText] = useState('');
  const [selection, setSelection] = useState(NO_SELECTION);

  // Like the paginated list of a category's events: any change of what is shown goes back to the first page and
  // clears the selection, so only rows on screen are ever selected. `changes` can set `page` itself.
  const changeQuery = useCallback(changes => {
    setQuery(previous => ({...previous, page: 1, ...changes}));
    setSelection(NO_SELECTION);
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => changeQuery({search: searchText.trim()}), 300);
    return () => clearTimeout(timer);
  }, [searchText, changeQuery]);

  const {
    lastData: columnsData,
    error: columnsError,
    reFetch: reFetchColumns,
  } = useIndicoAxios(columnsUrl);

  const filterParams = {filter: filterArgs(query.filters), q: query.search};
  const {lastData, error, loading, reFetch} = useIndicoAxios({
    url: dataUrl,
    params: {
      ...filterParams,
      sort: query.sortBy,
      direction: query.sortDirection === SortDirection.DESC ? 'desc' : 'asc',
      page: query.page,
      per_page: query.perPage,
    },
  });

  useEffect(() => {
    if (lastData && !lastData.registrations.length && lastData.total && query.page > 1) {
      setQuery(previous => ({...previous, page: Math.ceil(lastData.total / previous.perPage)}));
    }
  }, [lastData, query.page]);

  // "Select them all": every registration matching the filters, also on the other pages
  const selectAllMatching = async () => {
    let response;
    try {
      response = await indicoAxios.get(selectionUrl, {params: filterParams});
    } catch (err) {
      handleAxiosError(err);
      return;
    }
    setSelection(
      response.data.length
        ? {ids: new Set(response.data.map(r => r.id)), all: response.data}
        : NO_SELECTION
    );
  };

  const reload = async () => {
    try {
      await Promise.all([reFetch(), reFetchColumns()]);
    } catch {
      // the hook already shows the error dialog; the list keeps the previous rows
    }
    if (selection.all) {
      await selectAllMatching();
    }
  };

  if (!lastData || !columnsData) {
    return error || columnsError ? null : (
      <Loader active inline="centered" styleName="delayed-loader" style={{marginTop: '3em'}} />
    );
  }

  return (
    <RegistrationList
      registrations={lastData.registrations}
      total={lastData.total}
      dynamicColumns={columnsData.dynamic_columns}
      filterOptions={columnsData.filter_options}
      query={query}
      onChangeQuery={changeQuery}
      searchText={searchText}
      onChangeSearchText={setSearchText}
      selection={selection}
      onChangeSelection={setSelection}
      onSelectAllMatching={selectAllMatching}
      loading={loading}
      multiEvent={multiEvent}
      onReload={reload}
    />
  );
}

AllRegistrations.propTypes = {
  dataUrl: PropTypes.string.isRequired,
  columnsUrl: PropTypes.string.isRequired,
  selectionUrl: PropTypes.string.isRequired,
  multiEvent: PropTypes.bool,
};

AllRegistrations.defaultProps = {
  multiEvent: false,
};

function RegistrationList({
  registrations,
  total,
  dynamicColumns,
  filterOptions,
  query,
  onChangeQuery,
  searchText,
  onChangeSearchText,
  selection,
  onChangeSelection,
  onSelectAllMatching,
  loading,
  multiEvent,
  onReload,
}) {
  const staticColumns = useMemo(
    () =>
      COLUMNS.filter(column => multiEvent || !column.multiEventOnly).map(
        ({multiEventOnly, ...column}) => column
      ),
    [multiEvent]
  );
  const columns = useMemo(
    () => [
      ...staticColumns,
      ...dynamicColumns.map(column => ({
        key: column.key,
        filterCaptions: column.filter_options,
        label: column.form_title
          ? `${column.label} (${formName(column, multiEvent)})`
          : column.label,
        width: 160,
        flexGrow: 1,
        disableSort: true,
      })),
    ],
    [staticColumns, dynamicColumns, multiEvent]
  );
  const menuGroups = useMemo(
    () => buildMenuGroups(staticColumns, dynamicColumns, multiEvent),
    [staticColumns, dynamicColumns, multiEvent]
  );
  const [visibleColumns, setVisibleColumns] = useState(DEFAULT_COLUMNS);

  const filterMenus = useMemo(
    () => buildFilterMenus(filterOptions, columns, multiEvent),
    [filterOptions, columns, multiEvent]
  );

  const selectedRegistrations = useMemo(
    () => selection.all || registrations.filter(r => selection.ids.has(r.id)),
    [registrations, selection]
  );
  const pageSelected =
    registrations.length > 0 && registrations.every(r => selection.ids.has(r.id));
  const pageCount = Math.ceil(total / query.perPage);

  const showModeration =
    filterOptions.forms.some(form => form.moderation_enabled) ||
    filterOptions.states.some(state => state.value === 'pending');

  const showCheckIn = !multiEvent;

  const toggleRow = id => {
    const ids = new Set(selection.all ? registrations.map(r => r.id) : selection.ids);
    if (ids.has(id)) {
      ids.delete(id);
    } else {
      ids.add(id);
    }
    onChangeSelection({ids, all: null});
  };

  const toggleAll = () => {
    onChangeSelection(
      pageSelected ? NO_SELECTION : {ids: new Set(registrations.map(r => r.id)), all: null}
    );
  };

  const selectionLink = (content, onClick) => (
    <a
      href="#"
      onClick={evt => {
        evt.preventDefault();
        onClick();
      }}
    >
      {content}
    </a>
  );

  // The page controls are below the table: after using them, show the top of the table again (only if it's
  // scrolled out of view), instead of leaving the user at the bottom of the new page.
  const tableRef = useRef(null);
  const changePage = changes => {
    onChangeQuery(changes);
    if (tableRef.current.getBoundingClientRect().top < 0) {
      tableRef.current.scrollIntoView();
    }
  };

  const toggleColumn = key => {
    setVisibleColumns(
      visibleColumns.includes(key)
        ? visibleColumns.filter(visibleKey => visibleKey !== key)
        : [...visibleColumns, key]
    );
  };

  return (
    <>
      <div styleName="toolbar">
        <div styleName="toolbar-left">
          <Dropdown text={Translate.string('Columns')} button scrolling>
            <Dropdown.Menu onClick={evt => evt.stopPropagation()}>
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
              <PluralTranslate count={selectedRegistrations.length}>
                <Singular>
                  <Param name="count" value={selectedRegistrations.length} /> registration selected
                </Singular>
                <Plural>
                  <Param name="count" value={selectedRegistrations.length} /> registrations selected
                </Plural>
              </PluralTranslate>
            </span>
          )}
          {loading && <Loader active inline size="tiny" styleName="delayed-loader" />}
        </div>
        <ListFilter
          list={registrations}
          filterOptions={filterMenus}
          filters={query.filters}
          onChangeFilters={filters => onChangeQuery({filters})}
          searchText={searchText}
          onChangeSearchText={onChangeSearchText}
        />
      </div>
      {pageSelected && total > registrations.length && (
        <div styleName="selection-message">
          {selection.all ? (
            <>
              <PluralTranslate count={total}>
                <Singular>
                  All <Param name="count" value={total} /> registration is selected.
                </Singular>
                <Plural>
                  All <Param name="count" value={total} /> registrations are selected.
                </Plural>
              </PluralTranslate>{' '}
              {selectionLink(<Translate>Select only the current page.</Translate>, () =>
                onChangeSelection({ids: new Set(registrations.map(r => r.id)), all: null})
              )}
            </>
          ) : (
            <>
              <PluralTranslate count={total}>
                <Singular>
                  Only <Param name="selected" value={registrations.length} /> out of{' '}
                  <Param name="count" value={total} /> registration is selected.
                </Singular>
                <Plural>
                  Only <Param name="selected" value={registrations.length} /> out of{' '}
                  <Param name="count" value={total} /> registrations are selected.
                </Plural>
              </PluralTranslate>{' '}
              {selectionLink(
                <PluralTranslate count={total}>
                  <Singular>
                    Select all <Param name="count" value={total} /> registration.
                  </Singular>
                  <Plural>
                    Select all <Param name="count" value={total} /> registrations.
                  </Plural>
                </PluralTranslate>,
                onSelectAllMatching
              )}
            </>
          )}
        </div>
      )}
      <div styleName={loading ? 'table-wrapper loading' : 'table-wrapper'} ref={tableRef}>
        <WindowScroller>
          {({height, isScrolling, onChildScroll, scrollTop}) => (
            <AutoSizer disableHeight>
              {({width}) => (
                <Table
                  autoHeight
                  styleName="table"
                  width={width}
                  height={height}
                  isScrolling={isScrolling}
                  onScroll={onChildScroll}
                  scrollTop={scrollTop}
                  headerHeight={40}
                  rowHeight={32}
                  rowCount={registrations.length}
                  rowGetter={({index}) => registrations[index]}
                  sort={onChangeQuery}
                  sortBy={query.sortBy}
                  sortDirection={query.sortDirection}
                  selection={selection}
                >
                  <Column
                    dataKey="selected"
                    width={40}
                    flexShrink={0}
                    disableSort
                    headerRenderer={() => (
                      <Checkbox
                        checked={pageSelected}
                        indeterminate={!pageSelected && selectedRegistrations.length > 0}
                        onChange={toggleAll}
                      />
                    )}
                    cellRenderer={({rowData}) => (
                      <Checkbox
                        checked={selection.ids.has(rowData.id)}
                        onChange={() => toggleRow(rowData.id)}
                      />
                    )}
                  />
                  {columns
                    .filter(({key}) => visibleColumns.includes(key))
                    .map(({key, filterCaptions, ...columnProps}) => (
                      <Column key={key} dataKey={key} {...columnProps} />
                    ))}
                </Table>
              )}
            </AutoSizer>
          )}
        </WindowScroller>
      </div>
      {total > PAGE_SIZES[0] && (
        <div styleName="pagination">
          {pageCount > 1 && (
            <Pagination
              activePage={query.page}
              totalPages={pageCount}
              onPageChange={(evt, {activePage}) => changePage({page: Number(activePage)})}
              ellipsisItem={null}
              boundaryRange={0}
              siblingRange={4}
              firstItem={{content: <Icon name="angle double left" />, icon: true}}
              prevItem={{content: <Icon name="angle left" />, icon: true}}
              nextItem={{content: <Icon name="angle right" />, icon: true}}
              lastItem={{content: <Icon name="angle double right" />, icon: true}}
            />
          )}
          <span>
            <Translate>Rows per page:</Translate>{' '}
            <Dropdown
              selection
              compact
              options={PAGE_SIZES.map(size => ({key: size, value: size, text: size}))}
              value={query.perPage}
              onChange={(evt, {value}) => changePage({perPage: value})}
            />
          </span>
        </div>
      )}
    </>
  );
}

RegistrationList.propTypes = {
  registrations: PropTypes.arrayOf(PropTypes.object).isRequired,
  total: PropTypes.number.isRequired,
  dynamicColumns: PropTypes.arrayOf(
    PropTypes.shape({
      key: PropTypes.string.isRequired,
      label: PropTypes.string.isRequired,
      group: PropTypes.oneOf(['personal_data', 'custom', 'form', 'other']).isRequired,
      form_id: PropTypes.number,
      form_title: PropTypes.string,
      event_id: PropTypes.number,
      event_title: PropTypes.string,
      filter_options: PropTypes.arrayOf(PropTypes.string),
    })
  ).isRequired,
  filterOptions: PropTypes.shape({
    events: PropTypes.arrayOf(PropTypes.shape({value: PropTypes.string, text: PropTypes.string})),
    forms: PropTypes.arrayOf(
      PropTypes.shape({
        value: PropTypes.string,
        form_title: PropTypes.string,
        event_title: PropTypes.string,
        moderation_enabled: PropTypes.bool,
      })
    ),
    states: PropTypes.arrayOf(PropTypes.shape({value: PropTypes.string, text: PropTypes.string})),
    consents: PropTypes.arrayOf(PropTypes.shape({value: PropTypes.string, text: PropTypes.string})),
    tags: PropTypes.arrayOf(
      PropTypes.shape({value: PropTypes.string, text: PropTypes.string, color: PropTypes.string})
    ),
  }).isRequired,
  query: PropTypes.shape({
    filters: PropTypes.objectOf(PropTypes.object).isRequired,
    search: PropTypes.string.isRequired,
    sortBy: PropTypes.string.isRequired,
    sortDirection: PropTypes.oneOf([SortDirection.ASC, SortDirection.DESC]).isRequired,
    page: PropTypes.number.isRequired,
    perPage: PropTypes.number.isRequired,
  }).isRequired,
  onChangeQuery: PropTypes.func.isRequired,
  searchText: PropTypes.string.isRequired,
  onChangeSearchText: PropTypes.func.isRequired,
  selection: PropTypes.shape({
    ids: PropTypes.instanceOf(Set).isRequired,
    all: PropTypes.arrayOf(PropTypes.object),
  }).isRequired,
  onChangeSelection: PropTypes.func.isRequired,
  onSelectAllMatching: PropTypes.func.isRequired,
  loading: PropTypes.bool.isRequired,
  multiEvent: PropTypes.bool.isRequired,
  onReload: PropTypes.func.isRequired,
};
