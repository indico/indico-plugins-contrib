// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import React, {useRef} from 'react';
import {AutoSizer, Column, Table, WindowScroller} from 'react-virtualized';
import {Checkbox, Dropdown, Icon, Pagination} from 'semantic-ui-react';

import {MessageBox} from 'indico/react/components';

import {filterArgs, TableColumn} from './columns';
import {Translate} from './i18n';
import {Query, Registration, Selection} from './types';

import './RegistrationTable.module.scss';

const PAGE_SIZES = [25, 50, 100, 200];

interface RegistrationTableProps {
  registrations: Registration[];
  total: number;
  columns: TableColumn[];
  query: Query;
  onChangeQuery: (changes: Partial<Query>) => void;
  selection: Selection;
  onChangeSelection: (selection: Selection) => void;
  dimmed: boolean;
}

export default function RegistrationTable({
  registrations,
  total,
  columns,
  query,
  onChangeQuery,
  selection,
  onChangeSelection,
  dimmed,
}: RegistrationTableProps) {
  const tableRef = useRef<HTMLDivElement>(null);
  const pageSelected =
    registrations.length > 0 && registrations.every(r => selection.ids.has(r.id));
  const pageCount = Math.ceil(total / query.perPage);

  const toggleRow = (id: number) => {
    const ids = new Set(selection.all ? registrations.map(r => r.id) : selection.ids);
    if (ids.has(id)) {
      ids.delete(id);
    } else {
      ids.add(id);
    }
    onChangeSelection({ids, all: null});
  };

  const toggleAll = () => {
    onChangeSelection({
      ids: new Set(pageSelected ? [] : registrations.map(r => r.id)),
      all: null,
    });
  };

  const changePage = (changes: Partial<Query>) => {
    onChangeQuery(changes);
    if (tableRef.current.getBoundingClientRect().top < 0) {
      window.scrollTo({top: 0, behavior: 'smooth'});
    }
  };

  return (
    <>
      <div styleName={dimmed ? 'table-wrapper loading' : 'table-wrapper'} ref={tableRef}>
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
                        indeterminate={!pageSelected && selection.ids.size > 0}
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
                  {columns.map(({key, filterCaptions, ...columnProps}) => (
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
              onChange={(evt, {value}) => changePage({perPage: Number(value)})}
            />
          </span>
        </div>
      )}
    </>
  );
}
