// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import React, {useState} from 'react';
import {Dropdown, Message} from 'semantic-ui-react';

import {RequestConfirm} from 'indico/react/components';
import {FinalCheckbox, FinalTextArea} from 'indico/react/forms';
import {FinalModalForm} from 'indico/react/forms/final-form';
import {indicoAxios} from 'indico/utils/axios';

import {keepOpenOnDisabledClick} from './actions';
import {PluralTranslate, Translate} from './i18n';
import {ActionMessages, RunAction, SelectedRegistration} from './types';

type Action = 'approve' | 'reject' | 'reset';

const notPendingMessage = (count: number) =>
  PluralTranslate.string(
    '{count} registration was not pending and has been skipped.',
    '{count} registrations were not pending and have been skipped.',
    count,
    {count}
  );

const MESSAGES: Record<Action, ActionMessages> = {
  approve: {
    changed: count =>
      PluralTranslate.string(
        '{count} registration was approved.',
        '{count} registrations were approved.',
        count,
        {count}
      ),
    skipped: notPendingMessage,
  },
  reject: {
    changed: count =>
      PluralTranslate.string(
        '{count} registration was rejected.',
        '{count} registrations were rejected.',
        count,
        {count}
      ),
    skipped: notPendingMessage,
  },
  reset: {
    changed: count =>
      PluralTranslate.string(
        '{count} registration was reset.',
        '{count} registrations were reset.',
        count,
        {count}
      ),
    skipped: (count: number) =>
      PluralTranslate.string(
        '{count} registration cannot be reset and has been skipped.',
        '{count} registrations cannot be reset and have been skipped.',
        count,
        {count}
      ),
  },
};

interface ModerationActionProps {
  selectedRegistrations: SelectedRegistration[];
  moderateUrl: string;
  onRun: RunAction;
}

export default function ModerationAction({
  selectedRegistrations,
  moderateUrl,
  onRun,
}: ModerationActionProps) {
  const [running, setRunning] = useState(false);
  const [dialog, setDialog] = useState<Action | null>(null);
  const pending = selectedRegistrations.filter(r => r.state_name === 'pending');
  const resettable = selectedRegistrations.filter(
    r =>
      ['rejected', 'withdrawn'].includes(r.state_name) ||
      (['complete', 'unpaid'].includes(r.state_name) && r.form_moderation_enabled)
  );
  const mixedModeration =
    new Set(selectedRegistrations.map(r => r.form_moderation_enabled)).size > 1;

  const run = async (
    action: Action,
    registrations: SelectedRegistration[],
    fields: {rejection_reason?: string; attach_rejection_reason?: boolean} = {}
  ) => {
    setRunning(true);
    await onRun(
      () =>
        indicoAxios.post(moderateUrl, {
          registration_ids: registrations.map(r => r.id),
          action,
          ...fields,
        }),
      MESSAGES[action]
    );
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
        requestFunc={() => run('approve', pending)}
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
            run('reject', pending, {
              rejection_reason: values.rejection_reason || '',
              attach_rejection_reason: values.attach_rejection_reason,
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
        requestFunc={() => run('reset', resettable)}
        onClose={() => setDialog(null)}
      >
        <Translate>Do you really want to reset the selected registrations?</Translate>
      </RequestConfirm>
    </>
  );
}
