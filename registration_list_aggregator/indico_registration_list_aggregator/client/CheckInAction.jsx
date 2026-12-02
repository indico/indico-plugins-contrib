// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import checkInURL from 'indico-url:event_registration.registrations_check_in';

import PropTypes from 'prop-types';
import React, {useState} from 'react';
import {Dropdown} from 'semantic-ui-react';

import {RequestConfirm} from 'indico/react/components';
import {handleAxiosError} from 'indico/utils/axios';

import {keepOpenOnDisabledClick, postPerForm} from './actions';
import {Translate} from './i18n';

// core only checks in registrations in these states and silently skips the others
const CAN_CHECK_IN = ['complete', 'unpaid'];

export default function CheckInAction({selectedRegistrations, onDone}) {
  const [running, setRunning] = useState(false);
  const [confirmingReset, setConfirmingReset] = useState(false);
  // only offer what would change something: "Check in" needs someone not checked in yet, the reset someone who is
  const notCheckedIn = selectedRegistrations.filter(
    r => !r.checked_in && CAN_CHECK_IN.includes(r.state_name)
  );
  const checkedIn = selectedRegistrations.filter(r => r.checked_in);

  const run = async newCheckedIn => {
    setRunning(true);
    try {
      // send only the registrations that change, so core doesn't log/signal a check-in for people already in
      await postPerForm(newCheckedIn ? notCheckedIn : checkedIn, checkInURL, {
        flag: newCheckedIn ? '1' : '0',
      });
    } catch (error) {
      handleAxiosError(error); // shows Indico's error dialog
    }
    // reload even if a form failed: the other forms may have changed. The spinner stays until the rows are
    // fresh, otherwise the old values would show for a moment (about 2 s on a big category page).
    await onDone();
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
        {/* same warning as core */}
        <Translate>
          Are you sure you want to reset the check-in info? The original check-in time will be lost.
        </Translate>
      </RequestConfirm>
    </>
  );
}

CheckInAction.propTypes = {
  selectedRegistrations: PropTypes.arrayOf(PropTypes.object).isRequired,
  onDone: PropTypes.func.isRequired, // called after the action, to reload the list
};
