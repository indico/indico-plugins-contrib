// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import ReactDOM from 'react-dom';
import {Button, Loader} from 'semantic-ui-react';

import {MessageBox} from 'indico/react/components';
import {useIndicoAxios} from 'indico/react/hooks';
import {handleAxiosError, indicoAxios} from 'indico/utils/axios';

import CheckInAction from './CheckInAction';
import {buildColumns, DEFAULT_COLUMNS, filterArgs} from './columns';
import {PluralTranslate} from './i18n';
import ModerationAction from './ModerationAction';
import RegistrationTable from './RegistrationTable';
import RegistrationToolbar from './RegistrationToolbar';
import SelectionMessage from './SelectionMessage';
import {ActionResult, Query, RunAction, SelectedRegistration, Selection} from './types';

import './AllRegistrations.module.scss';

const NO_SELECTION: Selection = {ids: new Set(), all: null};

const lockedMessage = (count: number) =>
  PluralTranslate.string(
    '{count} registration is in a locked event and has been skipped.',
    '{count} registrations are in a locked event and have been skipped.',
    count,
    {count}
  );

interface AllRegistrationsProps {
  dataUrl: string;
  columnsUrl: string;
  selectionUrl: string;
  moderateUrl: string;
  multiEvent?: boolean;
  locked?: boolean;
  canCheckIn?: boolean;
  canModerate?: boolean;
}

export default function AllRegistrations({
  dataUrl,
  columnsUrl,
  selectionUrl,
  moderateUrl,
  multiEvent = false,
  locked = false,
  canCheckIn = true,
  canModerate = true,
}: AllRegistrationsProps) {
  const [query, setQuery] = useState<Query>({
    filters: {},
    search: '',
    sortBy: 'friendly_id',
    sortDirection: 'ASC',
    page: 1,
    perPage: 50,
  });
  const queryRef = useRef(query);
  queryRef.current = query;
  const [searchText, setSearchText] = useState('');
  const [selection, setSelection] = useState(NO_SELECTION);
  const [selectingAll, setSelectingAll] = useState(false);
  const [actionRunning, setActionRunning] = useState(false);
  const [actionResult, setActionResult] = useState<ActionResult | null>(null);
  const [visibleColumns, setVisibleColumns] = useState(DEFAULT_COLUMNS);

  const changeQuery = useCallback((changes: Partial<Query>) => {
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
      direction: query.sortDirection === 'DESC' ? 'desc' : 'asc',
      page: query.page,
      per_page: query.perPage,
      column: visibleColumns,
    },
  });

  useEffect(() => {
    if (lastData && !lastData.registrations.length && lastData.total && query.page > 1) {
      setQuery(previous => ({...previous, page: Math.ceil(lastData.total / previous.perPage)}));
    }
  }, [lastData, query.page]);

  const columnSetup = useMemo(
    () => columnsData && buildColumns(columnsData, multiEvent),
    [columnsData, multiEvent]
  );

  const selectAllMatching = async () => {
    const requestedQuery = query;
    let response;
    setSelectingAll(true);
    try {
      response = await indicoAxios.get<SelectedRegistration[]>(selectionUrl, {
        params: filterParams,
      });
    } catch (err) {
      handleAxiosError(err);
      return;
    } finally {
      setSelectingAll(false);
    }
    if (queryRef.current !== requestedQuery) {
      return;
    }
    setSelection(
      response.data.length
        ? {ids: new Set(response.data.map(r => r.id)), all: response.data}
        : NO_SELECTION
    );
  };

  const runAction: RunAction = async (request, messages) => {
    setActionRunning(true);
    setActionResult(null);
    let succeeded = false;
    try {
      const {data} = await request();
      setActionResult({
        changed: data.changed ? messages.changed(data.changed) : null,
        skipped: data.skipped ? messages.skipped(data.skipped) : null,
        locked: data.locked ? lockedMessage(data.locked) : null,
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

  const toggleColumn = (key: string) => {
    setVisibleColumns(
      visibleColumns.includes(key)
        ? visibleColumns.filter(visibleKey => visibleKey !== key)
        : [...visibleColumns, key]
    );
  };

  if (!lastData || !columnSetup) {
    return error || columnsError ? null : (
      <Loader active inline="centered" styleName="delayed-loader" style={{marginTop: '3em'}} />
    );
  }

  const {registrations, total} = lastData;
  const {columns, menuGroups, filterMenus} = columnSetup;
  const filterOptions = columnsData.filter_options;
  const selectedRegistrations: SelectedRegistration[] =
    selection.all || registrations.filter(r => selection.ids.has(r.id));
  const pageSelected =
    registrations.length > 0 && registrations.every(r => selection.ids.has(r.id));
  const showModeration =
    canModerate &&
    !locked &&
    (filterOptions.forms.some(form => form.moderation_enabled) ||
      filterOptions.states.some(state => state.value === 'pending'));
  const showCheckIn = canCheckIn && !multiEvent && !locked;
  const busy = selectingAll || actionRunning;

  return (
    <div styleName={busy ? 'busy' : undefined} inert={busy ? '' : undefined}>
      <RegistrationToolbar
        menuGroups={menuGroups}
        visibleColumns={visibleColumns}
        onToggleColumn={toggleColumn}
        actions={
          (showCheckIn || showModeration) && (
            <Button.Group>
              {showCheckIn && (
                <CheckInAction selectedRegistrations={selectedRegistrations} onRun={runAction} />
              )}
              {showModeration && (
                <ModerationAction
                  selectedRegistrations={selectedRegistrations}
                  moderateUrl={moderateUrl}
                  onRun={runAction}
                />
              )}
            </Button.Group>
          )
        }
        selectedCount={selectedRegistrations.length}
        showLoader={(loading || selectingAll) && !actionRunning}
        filterMenus={filterMenus}
        filters={query.filters}
        onChangeFilters={filters => changeQuery({filters})}
        searchText={searchText}
        onChangeSearchText={setSearchText}
      />
      {actionResult &&
        ReactDOM.createPortal(
          <>
            {actionResult.changed && <MessageBox type="success">{actionResult.changed}</MessageBox>}
            {actionResult.skipped && <MessageBox type="warning">{actionResult.skipped}</MessageBox>}
            {actionResult.locked && <MessageBox type="warning">{actionResult.locked}</MessageBox>}
          </>,
          document.getElementById('flashed-messages')
        )}
      {pageSelected && total > registrations.length && (
        <SelectionMessage
          pageSize={registrations.length}
          total={total}
          allSelected={!!selection.all}
          onSelectPage={() => setSelection({ids: new Set(registrations.map(r => r.id)), all: null})}
          onSelectAll={selectAllMatching}
        />
      )}
      <RegistrationTable
        registrations={registrations}
        total={total}
        columns={columns.filter(({key}) => visibleColumns.includes(key))}
        query={query}
        onChangeQuery={changeQuery}
        selection={selection}
        onChangeSelection={setSelection}
        dimmed={loading && !busy}
      />
    </div>
  );
}
