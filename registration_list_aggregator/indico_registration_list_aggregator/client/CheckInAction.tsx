// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import checkInURL from 'indico-url:plugin_registration_list_aggregator.api_all_registrations_check_in';

import React, {useState} from 'react';
import {Dropdown} from 'semantic-ui-react';

import {RequestConfirm} from 'indico/react/components';
import {indicoAxios} from 'indico/utils/axios';

import {keepOpenOnDisabledClick} from './actions';
import {PluralTranslate, Translate} from './i18n';
import {ActionMessages, RunAction, SelectedRegistration} from './types';

const CAN_CHECK_IN = ['complete', 'unpaid'];

const skippedMessage = (count: number) =>
  PluralTranslate.string(
    '{count} registration cannot be checked in and has been skipped.',
    '{count} registrations cannot be checked in and have been skipped.',
    count,
    {count}
  );

const MESSAGES: Record<'checkIn' | 'reset', ActionMessages> = {
  checkIn: {
    changed: count =>
      PluralTranslate.string(
        '{count} registration was checked in.',
        '{count} registrations were checked in.',
        count,
        {count}
      ),
    skipped: skippedMessage,
  },
  reset: {
    changed: count =>
      PluralTranslate.string(
        'The check-in of {count} registration was reset.',
        'The check-in of {count} registrations was reset.',
        count,
        {count}
      ),
    skipped: skippedMessage,
  },
};

interface CheckInActionProps {
  selectedRegistrations: SelectedRegistration[];
  onRun: RunAction;
}

export default function CheckInAction({selectedRegistrations, onRun}: CheckInActionProps) {
  const [running, setRunning] = useState(false);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const notCheckedIn = selectedRegistrations.filter(
    r => !r.checked_in && CAN_CHECK_IN.includes(r.state_name)
  );
  const checkedIn = selectedRegistrations.filter(r => r.checked_in);

  const run = async (newCheckedIn: boolean) => {
    const targets = newCheckedIn ? notCheckedIn : checkedIn;
    setRunning(true);
    await onRun(
      () =>
        indicoAxios.post(checkInURL({event_id: targets[0].event_id}), {
          registration_ids: targets.map(r => r.id),
          checked_in: newCheckedIn,
        }),
      newCheckedIn ? MESSAGES.checkIn : MESSAGES.reset
    );
    setRunning(false);
  };

  return (
    <>
      <Dropdown
        text={Translate.string('Check-in')}
        button
        loading={running}
        disabled={running || (notCheckedIn.length === 0 && checkedIn.length === 0)}
      >
        <Dropdown.Menu onClick={keepOpenOnDisabledClick}>
          <Dropdown.Item
            icon="map marker alternate"
            text={Translate.string('Check in')}
            disabled={notCheckedIn.length === 0}
            onClick={() => run(true)}
          />
          <Dropdown.Item
            icon="close"
            text={Translate.string('Reset check-in')}
            disabled={checkedIn.length === 0}
            onClick={() => setConfirmingReset(true)}
          />
        </Dropdown.Menu>
      </Dropdown>
      <RequestConfirm
        open={confirmingReset}
        header={Translate.string('Reset check-in')}
        confirmText={Translate.string('Reset check-in')}
        negative
        requestFunc={() => run(false)}
        onClose={() => setConfirmingReset(false)}
      >
        <Translate>
          Are you sure you want to reset the check-in info? The original check-in time will be lost.
        </Translate>
      </RequestConfirm>
    </>
  );
}
