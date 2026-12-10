// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import _ from 'lodash';
import PropTypes from 'prop-types';
import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import ReactDOM from 'react-dom';
import {AutoSizer, Column, SortDirection, Table, WindowScroller} from 'react-virtualized';
import {Button, Checkbox, Dropdown, Icon, Label, Loader, Pagination} from 'semantic-ui-react';

import {ListFilter, MessageBox} from 'indico/react/components';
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
    cellRenderer: ({cellData}) =>
      cellData.map(tag => (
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

const GROUP_HEADERS = {
  general: Translate.string('General'),
  personal_data: Translate.string('Personal data'),
  custom: Translate.string('Custom fields'),
  other: Translate.string('Other'),
};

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

function filterArgs(filters) {
  return Object.entries(filters).flatMap(([key, selected]) =>
    Object.keys(selected).map(value => `${key}=${value}`)
  );
}

const PAGE_SIZES = [25, 50, 100, 200];

const NO_SELECTION = {ids: new Set(), all: null};

export default function AllRegistrations({
  dataUrl,
  columnsUrl,
  selectionUrl,
  moderateUrl,
  multiEvent,
}) {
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
  const [selectingAll, setSelectingAll] = useState(false);
  const [actionRunning, setActionRunning] = useState(false);
  const [actionResult, setActionResult] = useState(null);

  const changeQuery = useCallback(changes => {
    setQuery(previous => ({...previous, page: 1, ...changes}));
    setSelection(NO_SELECTION);
    setActionResult(null);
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

  const selectAllMatching = async () => {
    let response;
    setSelectingAll(true);
    try {
      response = await indicoAxios.get(selectionUrl, {params: filterParams});
    } catch (err) {
      handleAxiosError(err);
      return;
    } finally {
      setSelectingAll(false);
    }
    setSelection(
      response.data.length
        ? {ids: new Set(response.data.map(r => r.id)), all: response.data}
        : NO_SELECTION
    );
  };

  const runAction = async (request, messages) => {
    setActionRunning(true);
    setActionResult(null);
    let succeeded = false;
    try {
      const {data} = await request();
      setActionResult({
        changed: data.changed ? messages.changed(data.changed) : null,
        skipped: data.skipped ? messages.skipped(data.skipped) : null,
      });
      succeeded = true;
    } catch (err) {
      handleAxiosError(err);
    }
    try {
      await Promise.all([reFetch(), reFetchColumns()]);
    } catch {
      // the hook already shows the error dialog; the list keeps the previous rows
    }
    if (succeeded) {
      setSelection(NO_SELECTION);
    }
    setActionRunning(false);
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
      selectingAll={selectingAll}
      actionRunning={actionRunning}
      actionResult={actionResult}
      loading={loading}
      multiEvent={multiEvent}
      moderateUrl={moderateUrl}
      onRunAction={runAction}
    />
  );
}

AllRegistrations.propTypes = {
  dataUrl: PropTypes.string.isRequired,
  columnsUrl: PropTypes.string.isRequired,
  selectionUrl: PropTypes.string.isRequired,
  moderateUrl: PropTypes.string.isRequired,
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
  selectingAll,
  actionRunning,
  actionResult,
  loading,
  multiEvent,
  moderateUrl,
  onRunAction,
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
  const busy = selectingAll || actionRunning;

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

  const tableRef = useRef(null);
  const changePage = changes => {
    onChangeQuery(changes);
    if (tableRef.current.getBoundingClientRect().top < 0) {
      window.scrollTo({top: 0, behavior: 'smooth'});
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
    <div styleName={busy ? 'busy' : undefined} inert={busy ? '' : undefined}>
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
                <CheckInAction selectedRegistrations={selectedRegistrations} onRun={onRunAction} />
              )}
              {showModeration && (
                <ModerationAction
                  selectedRegistrations={selectedRegistrations}
                  moderateUrl={moderateUrl}
                  onRun={onRunAction}
                />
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
          {(loading || selectingAll) && !actionRunning && (
            <Loader active inline size="tiny" styleName="delayed-loader" />
          )}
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
      {actionResult &&
        ReactDOM.createPortal(
          <>
            {actionResult.changed && <MessageBox type="success">{actionResult.changed}</MessageBox>}
            {actionResult.skipped && <MessageBox type="warning">{actionResult.skipped}</MessageBox>}
          </>,
          document.getElementById('flashed-messages')
        )}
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
      <div styleName={loading && !busy ? 'table-wrapper loading' : 'table-wrapper'} ref={tableRef}>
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
                  noRowsRenderer={() => (
                    <MessageBox type="info">
                      {query.search || filterArgs(query.filters).length ? (
                        <Translate>
                          The filtering criteria do not match with any of the existing
                          registrations.
                        </Translate>
                      ) : (
                        <Translate>There are no registrations yet.</Translate>
                      )}
                    </MessageBox>
                  )}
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
                        aria-label={Translate.string('Select current page')}
                        checked={pageSelected}
                        indeterminate={!pageSelected && selectedRegistrations.length > 0}
                        onChange={toggleAll}
                      />
                    )}
                    cellRenderer={({rowData}) => (
                      <Checkbox
                        aria-label={Translate.string('Select {name}', {name: rowData.full_name})}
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
    </div>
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
  selectingAll: PropTypes.bool.isRequired,
  actionRunning: PropTypes.bool.isRequired,
  actionResult: PropTypes.shape({
    changed: PropTypes.string,
    skipped: PropTypes.string,
  }),
  loading: PropTypes.bool.isRequired,
  multiEvent: PropTypes.bool.isRequired,
  moderateUrl: PropTypes.string.isRequired,
  onRunAction: PropTypes.func.isRequired,
};

RegistrationList.defaultProps = {
  actionResult: null,
};
