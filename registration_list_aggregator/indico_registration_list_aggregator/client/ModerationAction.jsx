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

// The "Moderation" menu of a form's registration list, for registrations from any number of forms.
// Approve and reject only apply to pending registrations (core skips the others); reset puts registrations
// back to pending (see `resettable`).
export default function ModerationAction({selectedRegistrations, onDone}) {
  const [running, setRunning] = useState(false);
  const [dialog, setDialog] = useState(null); // 'approve', 'reject', 'reset' or null
  const pending = selectedRegistrations.filter(r => r.state_name === 'pending');
  // what core's reset actually changes: rejected/withdrawn go back to pending, and so do complete/unpaid ones,
  // but only if their form has moderation enabled (without moderation there's no pending step to go back to)
  const resettable = selectedRegistrations.filter(
    r =>
      ['rejected', 'withdrawn'].includes(r.state_name) ||
      (['complete', 'unpaid'].includes(r.state_name) && r.form_moderation_enabled)
  );
  // Registrations from moderated and unmoderated forms together: an action would silently skip some of them
  // (e.g. reset only changes the moderated form's ones), which is misleading, so nothing is offered.
  // A Set keeps unique values, so its size is 2 when both true and false are present.
  const mixedModeration =
    new Set(selectedRegistrations.map(r => r.form_moderation_enabled)).size > 1;

  // registrations: the ones to send; urlFunc: core's URL builder for the action; fields: extra form fields
  const run = async (registrations, urlFunc, fields) => {
    setRunning(true);
    try {
      await postPerForm(registrations, urlFunc, fields);
    } catch (error) {
      handleAxiosError(error); // shows Indico's error dialog
    }
    // reload even if a form failed: the other forms may have changed. The spinner (and the dialog) stay until
    // the rows are fresh, otherwise the old values would show for a moment (about 2 s on a big category page).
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
        {/* same text as core */}
        <Translate>
          Do you really want to approve the selected registrations? This will trigger a notification
          email for each registrant.
        </Translate>
      </RequestConfirm>

      {dialog === 'reject' && (
        // the same fields as core's reject dialog (RejectRegistrantsForm)
        <FinalModalForm
          id="reject-registrations"
          header={Translate.string('Reject registrations')}
          submitLabel={Translate.string('Reject')}
          disabledUntilChange={false} // the reason is optional, so the form can be submitted as it is
          initialValues={{rejection_reason: '', attach_rejection_reason: false}}
          onClose={() => setDialog(null)}
          onSubmit={values =>
            run(pending, rejectURL, {
              rejection_reason: values.rejection_reason || '',
              // a WTForms checkbox is "on" when the field is sent at all, so only send it when ticked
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
        {/* same text as core */}
        <Translate>Do you really want to reset the selected registrations?</Translate>
      </RequestConfirm>
    </>
  );
}

ModerationAction.propTypes = {
  selectedRegistrations: PropTypes.arrayOf(PropTypes.object).isRequired,
  onDone: PropTypes.func.isRequired, // called after the action, to reload the list
};
