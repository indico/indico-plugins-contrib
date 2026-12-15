// This file is part of the third-party Indico plugins.
// Copyright (C) 2026 CERN
//
// The third-party Indico plugins are free software; you can
// redistribute them and/or modify them under the terms of the;
// MIT License see the LICENSE file for more details.

import {AxiosResponse} from 'axios';
import {SemanticCOLORS} from 'semantic-ui-react';

export interface SelectedRegistration {
  id: number;
  event_id: number;
  state_name: string;
  checked_in: boolean;
  moderation_enabled: boolean;
}

export interface Registration extends SelectedRegistration {
  friendly_id: number;
  full_name: string;
  details_url: string;
  email: string;
  event_title: string;
  event_url: string;
  form_title: string;
  form_url: string;
  state: string;
  timezone: string;
  registration_date: string | null;
  modification_date: string | null;
  checked_in_date: string | null;
  tags: {title: string; color: SemanticCOLORS}[];
  price: string;
  payment_date: string | null;
  created_by: string;
  visibility: string;
  consent_to_publish: string;
  participant_hidden: boolean;
  receipts_count: number;
  // form field and plugin columns, keyed by column key
  [key: string]: unknown;
}

export interface DynamicColumn {
  key: string;
  label: string;
  group: 'personal_data' | 'custom' | 'form' | 'other';
  form_id: number | null;
  form_title: string | null;
  event_id: number | null;
  event_title: string | null;
  filter_options: string[] | null;
}

export interface FilterOption {
  value: string;
  text: string;
}

export interface FilterOptions {
  events: FilterOption[];
  forms: {value: string; form_title: string; event_title: string; moderation_enabled: boolean}[];
  states: FilterOption[];
  consents: FilterOption[];
  tags: (FilterOption & {color: SemanticCOLORS})[];
}

export interface ColumnsData {
  dynamic_columns: DynamicColumn[];
  filter_options: FilterOptions;
}

export interface Query {
  filters: Record<string, Record<string, FilterOption>>;
  search: string;
  sortBy: string;
  sortDirection: 'ASC' | 'DESC';
  page: number;
  perPage: number;
}

export interface Selection {
  ids: Set<number>;
  all: SelectedRegistration[] | null;
}

export interface ActionMessages {
  changed: (count: number) => string;
  skipped: (count: number) => string;
}

export type RunAction = (
  request: () => Promise<AxiosResponse<{changed: number; skipped: number; locked?: number}>>,
  messages: ActionMessages
) => Promise<void>;

export interface ActionResult {
  changed: string | null;
  skipped: string | null;
  locked: string | null;
}
