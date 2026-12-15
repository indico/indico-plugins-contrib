// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import reviewURL from 'indico-url:plugin_profile_affiliation_review.review';

import {FORM_ERROR, type FormApi} from 'final-form';
import React, {type CSSProperties, useEffect, useRef, useState} from 'react';
import {useField} from 'react-final-form';
import {AutoSizer, Column, Table} from 'react-virtualized';
import {Button, Checkbox, Header, Label, Loader, Message} from 'semantic-ui-react';

import {FinalDropdown, FinalSubmitButton} from 'indico/react/forms';
import {FinalModalForm} from 'indico/react/forms/final-form';
import {bindTranslateComponents, Param, Plural, Singular} from 'indico/react/i18n';
import {handleAxiosError, indicoAxios} from 'indico/utils/axios';

import './ProfileAffiliationReview.module.scss';

const {Translate, PluralTranslate} = bindTranslateComponents('profile_affiliation_review');

interface Candidate {
  id: number;
  name: string;
  country_name: string;
  code: string;
  alt_names: string[];
}

interface ReviewRow {
  user: {
    id: number;
    full_name: string;
    email: string;
    affiliation: string;
  };
  profile_url: string;
  candidates: Candidate[];
  preselected_affiliation_id: number | null;
}

interface ReviewScan {
  rows: ReviewRow[];
  selection_limit: number;
}

interface ReviewScanData extends ReviewScan {
  pendingPreselections: [string, number][];
}

interface ReviewResult {
  updated: number;
  skipped: number;
}

export default function ProfileAffiliationReview() {
  const [open, setOpen] = useState(false);

  return (
    <>
      <Button
        icon="users"
        content={Translate.string('Review profile affiliations')}
        onClick={() => setOpen(true)}
      />
      {open && <ReviewModal onClose={() => setOpen(false)} />}
    </>
  );
}

interface ReviewValues {
  selections?: Record<string, number>;
}

const FORM_ID = 'profile-affiliation-review';
const ROW_HEIGHT = 48;
const HEADER_HEIGHT = 40;

function ReviewModal({onClose}: {onClose: () => void}) {
  const [scanData, setScanData] = useState<ReviewScanData | null>(null);
  const [result, setResult] = useState<ReviewResult | null>(null);
  const [scanning, setScanning] = useState(false);
  const [hideUnmatched, setHideUnmatched] = useState(true);

  function preselectBatch(form: FormApi<ReviewValues>, scan: ReviewScanData) {
    const {pendingPreselections, selection_limit: limit} = scan;
    const batch = pendingPreselections.slice(0, limit);
    if (batch.length) {
      form.change('selections', Object.fromEntries(batch));
    }
    setScanData({...scan, pendingPreselections: pendingPreselections.slice(limit)});
  }

  async function scan(form: FormApi<ReviewValues>) {
    setScanning(true);
    try {
      const {data} = await indicoAxios.get<ReviewScan>(reviewURL({}));
      preselectBatch(form, {
        ...data,
        pendingPreselections: data.rows.flatMap(
          ({user: {id}, preselected_affiliation_id: affiliationId}) =>
            affiliationId === null ? [] : [[`target_${id}`, affiliationId]]
        ),
      });
      setResult(null);
    } catch (error) {
      handleAxiosError(error);
    } finally {
      setScanning(false);
    }
  }

  async function apply({selections}: ReviewValues, form: FormApi<ReviewValues>) {
    if (scanning || !scanData || !selections) {
      return;
    }
    const changes = scanData.rows.flatMap(({user}) => {
      const affiliationId = selections[`target_${user.id}`];
      return affiliationId
        ? [[user.id, {before: user.affiliation, affiliation_id: affiliationId}]]
        : [];
    });
    try {
      const {data} = await indicoAxios.post<ReviewResult>(reviewURL({}), {
        selections: Object.fromEntries(changes),
      });
      form.batch(() => {
        form.restart();
        preselectBatch(form, {
          ...scanData,
          rows: scanData.rows.filter(row => !selections[`target_${row.user.id}`]),
          pendingPreselections: scanData.pendingPreselections.filter(([key]) => !selections[key]),
        });
      });
      setResult(data);
    } catch (error) {
      return {[FORM_ERROR]: handleAxiosError(error)};
    }
  }

  return (
    <FinalModalForm
      id={FORM_ID}
      header={Translate.string('Review profile affiliations')}
      size="large"
      onClose={() => {
        if (!scanning) {
          onClose();
        }
      }}
      onSubmit={apply}
      noSubmitButton
      unloadPrompt
      unloadPromptRouter={false}
      extraActions={({form, dirty, submitting}) => (
        <>
          {scanData && (
            <Checkbox
              id={`${FORM_ID}-hide-unmatched`}
              styleName="filter-toggle"
              toggle
              checked={hideUnmatched}
              disabled={scanning || submitting}
              label={Translate.string('Hide profiles with no matches')}
              onChange={(_, {checked}) => setHideUnmatched(!!checked)}
            />
          )}
          <Button
            type="button"
            primary={!scanData}
            onClick={() => scan(form)}
            loading={scanning}
            disabled={scanning || submitting || dirty}
            content={scanData ? Translate.string('Scan again') : Translate.string('Scan profiles')}
          />
          {scanData && (
            <FinalSubmitButton
              form={`final-modal-form-${FORM_ID}`}
              label={Translate.string('Apply selected affiliations')}
              disabled={scanning}
            />
          )}
        </>
      )}
    >
      {({form, submitting}) => (
        <ReviewFields
          scanData={scanData}
          result={result}
          scanning={scanning}
          busy={submitting}
          hideUnmatched={hideUnmatched}
          onClear={() => form.restart()}
        />
      )}
    </FinalModalForm>
  );
}

function ReviewFields({
  scanData,
  result,
  scanning,
  busy,
  hideUnmatched,
  onClear,
}: {
  scanData: ReviewScan | null;
  result: ReviewResult | null;
  scanning: boolean;
  busy: boolean;
  hideUnmatched: boolean;
  onClear: () => void;
}) {
  // Register the whole selection so the form stays dirty when selected rows scroll out of view.
  const {
    input: {value: selections},
  } = useField<ReviewValues['selections']>('selections', {
    subscription: {value: true},
  });

  if (scanning) {
    return (
      <Translate as={Loader} active inline="centered" role="status">
        Scanning profiles…
      </Translate>
    );
  }

  if (!scanData) {
    return (
      <Translate as="p">
        Scan for profiles with free-text affiliations, then choose an organization for each profile
        you want to update.
      </Translate>
    );
  }

  const selectedCount = Object.keys(selections || {}).length;
  const atSelectionLimit = selectedCount >= scanData.selection_limit;
  const hasStrongMatches = scanData.rows.some(row => row.preselected_affiliation_id !== null);
  const rows = hideUnmatched ? scanData.rows.filter(row => row.candidates.length) : scanData.rows;

  return (
    <>
      {result && (
        <Message positive={!result.skipped} warning={!!result.skipped} visible role="status">
          <PluralTranslate count={result.updated}>
            <Singular>
              <Param name="count" value={result.updated} /> profile updated.
            </Singular>
            <Plural>
              <Param name="count" value={result.updated} /> profiles updated.
            </Plural>
          </PluralTranslate>
          {!!result.skipped && (
            <PluralTranslate as="div" count={result.skipped}>
              <Singular>
                <Param name="count" value={result.skipped} /> selection skipped. Scan again to
                review current values.
              </Singular>
              <Plural>
                <Param name="count" value={result.skipped} /> selections skipped. Scan again to
                review current values.
              </Plural>
            </PluralTranslate>
          )}
        </Message>
      )}
      {hasStrongMatches && (
        <Translate as={Message} info>
          An exact match may be preselected when it is the only suggestion. Review your selections
          before applying them.
        </Translate>
      )}
      {!!rows.length && (
        <ReviewTable
          rows={rows}
          selections={selections}
          busy={busy}
          atSelectionLimit={atSelectionLimit}
        />
      )}
      {!rows.length && !!scanData.rows.length && (
        <Translate as="p">No profiles with suggested affiliations.</Translate>
      )}
      {!scanData.rows.length && <Translate as="p">No profiles to review.</Translate>}
      {!!selectedCount && (
        <div styleName="selection-summary">
          <span role="status">
            <PluralTranslate count={selectedCount}>
              <Singular>
                <Param name="count" value={selectedCount} /> profile selected.
              </Singular>
              <Plural>
                <Param name="count" value={selectedCount} /> profiles selected.
              </Plural>
            </PluralTranslate>
            {atSelectionLimit && (
              <>
                {' '}
                <Translate>Selection limit reached.</Translate>
              </>
            )}
          </span>
          <Translate as={Button} type="button" size="small" basic disabled={busy} onClick={onClear}>
            Clear selections
          </Translate>
        </div>
      )}
    </>
  );
}

function ReviewTable({
  rows,
  selections,
  busy,
  atSelectionLimit,
}: {
  rows: ReviewRow[];
  selections: ReviewValues['selections'];
  busy: boolean;
  atSelectionLimit: boolean;
}) {
  const [openRowId, setOpenRowId] = useState<number | null>(null);
  const menuOpen = openRowId !== null;

  function closeMenu() {
    setOpenRowId(null);
  }

  useEffect(() => {
    if (!menuOpen) {
      return;
    }

    window.addEventListener('resize', closeMenu);
    return () => window.removeEventListener('resize', closeMenu);
  }, [menuOpen]);

  return (
    <div
      styleName="table"
      style={{
        height: HEADER_HEIGHT + rows.length * ROW_HEIGHT,
        minHeight: HEADER_HEIGHT + ROW_HEIGHT,
      }}
    >
      <AutoSizer>
        {({width, height}: {width: number; height: number}) => (
          <Table
            width={width}
            height={height}
            headerHeight={HEADER_HEIGHT}
            rowHeight={ROW_HEIGHT}
            rowCount={rows.length}
            onScroll={closeMenu}
            gridStyle={menuOpen ? {willChange: 'auto'} : undefined}
            rowGetter={({index}: {index: number}) => rows[index]}
          >
            <Column
              label={Translate.string('ID')}
              dataKey="id"
              width={50}
              flexShrink={0}
              cellDataGetter={({rowData}: {rowData: ReviewRow}) => rowData.user.id}
            />
            <Column
              label={Translate.string('Profile')}
              dataKey="name"
              width={155}
              flexGrow={1}
              cellRenderer={({rowData}: {rowData: ReviewRow}) => {
                const {
                  user: {full_name: name},
                  profile_url: profileURL,
                } = rowData;
                return (
                  <a href={profileURL} target="_blank" rel="noopener noreferrer" title={name}>
                    {name}
                  </a>
                );
              }}
            />
            <Column
              label={Translate.string('Email')}
              dataKey="email"
              width={210}
              flexGrow={1}
              cellRenderer={({rowData}: {rowData: ReviewRow}) => {
                const {email} = rowData.user;
                const at = email.lastIndexOf('@');
                return (
                  <span styleName="email" title={email}>
                    <span styleName="email-username">{email.slice(0, at)}</span>
                    <span styleName="email-domain">{email.slice(at)}</span>
                  </span>
                );
              }}
            />
            <Column
              label={Translate.string('Current affiliation')}
              dataKey="affiliation"
              width={170}
              flexGrow={1}
              cellDataGetter={({rowData}: {rowData: ReviewRow}) => rowData.user.affiliation}
            />
            <Column
              label={Translate.string('Suggested affiliations')}
              dataKey="candidates"
              width={255}
              flexGrow={2}
              cellRenderer={({rowData}: {rowData: ReviewRow}) => {
                const {
                  user: {id},
                  candidates,
                } = rowData;
                return candidates.length ? (
                  <CandidateDropdown
                    row={rowData}
                    disabled={busy || (atSelectionLimit && !selections?.[`target_${id}`])}
                    open={openRowId === id}
                    onOpen={() => setOpenRowId(id)}
                    onClose={() => setOpenRowId(previous => (previous === id ? null : previous))}
                  />
                ) : (
                  <Translate>No match found</Translate>
                );
              }}
            />
          </Table>
        )}
      </AutoSizer>
    </div>
  );
}

function CandidateDropdown({
  row,
  disabled,
  open,
  onOpen,
  onClose,
}: {
  row: ReviewRow;
  disabled: boolean;
  open: boolean;
  onOpen: () => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const count = row.candidates.length;
  const menuStyle =
    open && anchor
      ? ({
          '--menu-left': `${anchor.left}px`,
          '--menu-width': `${anchor.width}px`,
          '--menu-top': `${anchor.bottom}px`,
          '--menu-bottom': `calc(100vh - ${anchor.top}px)`,
        } as CSSProperties)
      : undefined;

  function openMenu() {
    if (ref.current) {
      setAnchor(ref.current.getBoundingClientRect());
      onOpen();
    }
  }

  return (
    <div styleName="selector" ref={ref} style={menuStyle}>
      <FinalDropdown
        name={`selections.target_${row.user.id}`}
        aria-label={Translate.string('Affiliation for {name}', {name: row.user.full_name})}
        placeholder={PluralTranslate.string(
          '{count} possible match found',
          '{count} possible matches found',
          count,
          {count}
        )}
        options={row.candidates.map(affiliation => {
          const {id, name, country_name: countryName, code, alt_names: altNames} = affiliation;
          return {
            key: id,
            value: id,
            text: code ? `${name} (${code})` : name,
            content: (
              <span styleName="candidate-option">
                <Header as="span" size="tiny">
                  {name}
                  {!!altNames.length && (
                    <Translate as="span" className="sub header">
                      Also known as <Param name="aliases" value={altNames.join(', ')} />
                    </Translate>
                  )}
                </Header>
                {(code || countryName) && (
                  <span styleName="candidate-labels">
                    {code && (
                      <Label as="span" basic size="mini" title={Translate.string('Short name')}>
                        {code}
                      </Label>
                    )}
                    {countryName && (
                      <Label as="span" basic size="mini" title={Translate.string('Country')}>
                        {countryName}
                      </Label>
                    )}
                  </span>
                )}
              </span>
            ),
          };
        })}
        parse={(value: number | '') => value || undefined}
        onOpen={openMenu}
        onClose={onClose}
        open={open && !disabled}
        disabled={disabled}
        selection
        fluid
        clearable
        search={false}
      />
    </div>
  );
}
