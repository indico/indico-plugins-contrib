// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import approveURL from 'indico-url:event_registration.registrations_approve';
import rejectURL from 'indico-url:event_registration.registrations_reject';
import resetURL from 'indico-url:event_registration.registrations_reset';

import PropTypes from 'prop-types';
import React, {useState} from 'react';
import {Dropdown, Message} from 'semantic-ui-react';

import {RequestConfirm} from 'indico/react/components';
import {FinalCheckbox, FinalTextArea} from 'indico/react/forms';
import {FinalModalForm} from 'indico/react/forms/final-form';
import {handleAxiosError} from 'indico/utils/axios';

import {keepOpenOnDisabledClick, postPerForm} from './actions';
import {Translate} from './i18n';

export default function ModerationAction({selectedRegistrations, onDone}) {
  const [running, setRunning] = useState(false);
  const [dialog, setDialog] = useState(null);
  const pending = selectedRegistrations.filter(r => r.state_name === 'pending');
  const resettable = selectedRegistrations.filter(
    r =>
      ['rejected', 'withdrawn'].includes(r.state_name) ||
      (['complete', 'unpaid'].includes(r.state_name) && r.form_moderation_enabled)
  );
  const mixedModeration =
    new Set(selectedRegistrations.map(r => r.form_moderation_enabled)).size > 1;

  const run = async (registrations, urlFunc, fields) => {
    setRunning(true);
    try {
      await postPerForm(registrations, urlFunc, fields);
    } catch (error) {
      handleAxiosError(error);
    }
    await onDone();
    setRunning(false);
    setDialog(null);
  };

  return (
    <>
      <Dropdown
        text={Translate.string('Moderation')}
        button
        loading={running}
        disabled={running || selectedRegistrations.length === 0}
      >
        <Dropdown.Menu onClick={keepOpenOnDisabledClick}>
          <Dropdown.Item
            icon="check"
            text={Translate.string('Approve registrations')}
            disabled={mixedModeration || pending.length === 0}
            onClick={() => setDialog('approve')}
          />
          <Dropdown.Item
            icon="close"
            text={Translate.string('Reject registrations')}
            disabled={mixedModeration || pending.length === 0}
            onClick={() => setDialog('reject')}
          />
          <Dropdown.Item
            icon="redo"
            text={Translate.string('Reset registrations')}
            disabled={mixedModeration || resettable.length === 0}
            onClick={() => setDialog('reset')}
          />
        </Dropdown.Menu>
      </Dropdown>

      <RequestConfirm
        open={dialog === 'approve'}
        header={Translate.string('Approve registrations')}
        confirmText={Translate.string('Approve')}
        requestFunc={() => run(pending, approveURL)}
        onClose={() => setDialog(null)}
      >
        <Translate>
          Do you really want to approve the selected registrations? This will trigger a notification
          email for each registrant.
        </Translate>
      </RequestConfirm>

      {dialog === 'reject' && (
        <FinalModalForm
          id="reject-registrations"
          header={Translate.string('Reject registrations')}
          submitLabel={Translate.string('Reject')}
          disabledUntilChange={false}
          initialValues={{rejection_reason: '', attach_rejection_reason: false}}
          onClose={() => setDialog(null)}
          onSubmit={values =>
            run(pending, rejectURL, {
              rejection_reason: values.rejection_reason || '',
              ...(values.attach_rejection_reason ? {attach_rejection_reason: 'y'} : {}),
              submitted: '1', // core's form only processes the submission when this field is present
            })
          }
        >
          <Message
            warning
            content={Translate.string(
              'Rejecting these registrations will trigger a notification email for each registrant.'
            )}
          />
          <FinalTextArea
            name="rejection_reason"
            label={Translate.string('Reason')}
            description={Translate.string('You can provide a reason for the rejection here.')}
          />
          <FinalCheckbox name="attach_rejection_reason" label={Translate.string('Attach reason')} />
        </FinalModalForm>
      )}

      <RequestConfirm
        open={dialog === 'reset'}
        header={Translate.string('Reset registrations')}
        confirmText={Translate.string('Reset')}
        negative
        requestFunc={() => run(resettable, resetURL)}
        onClose={() => setDialog(null)}
      >
        <Translate>Do you really want to reset the selected registrations?</Translate>
      </RequestConfirm>
    </>
  );
}

ModerationAction.propTypes = {
  selectedRegistrations: PropTypes.arrayOf(PropTypes.object).isRequired,
  onDone: PropTypes.func.isRequired,
};
