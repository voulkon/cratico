const makeEntity = (afm, name, role, total_amount, occurrences = 1, entity_type = 'company') => ({
  role,
  entity: { afm, name, entity_type },
  total_amount,
  occurrences,
  parent_key_paths: ['preview'],
});

export const PREVIEW_DATE_RANGE = {
  earliest: '2026-01-01',
  latest: '2026-11-30',
  span_days: 333,
};

export const PREVIEW_ACTIVITY_CHART = {
  granularity: 'month',
  stats: { max_amount: 420000, max_count: 4 },
  data: [
    { period: '2026-01-01', count: 1, amount: 45000 },
    { period: '2026-02-01', count: 0, amount: 0 },
    { period: '2026-03-01', count: 2, amount: 120000 },
    { period: '2026-04-01', count: 1, amount: 60000 },
    { period: '2026-05-01', count: 3, amount: 210000 },
    { period: '2026-06-01', count: 2, amount: 145000 },
    { period: '2026-07-01', count: 3, amount: 220000 },
    { period: '2026-08-01', count: 1, amount: 60000 },
    { period: '2026-09-01', count: 4, amount: 420000 },
    { period: '2026-10-01', count: 2, amount: 160000 },
    { period: '2026-11-01', count: 3, amount: 275000 },
  ],
};

export const PREVIEW_PAYMENTS_CHART = {
  granularity: 'month',
  stats: { max_amount: 180000, total_amount: 860000 },
  data: [
    { period: '2026-01-01', count: 1, amount: 40000 },
    { period: '2026-03-01', count: 1, amount: 95000 },
    { period: '2026-05-01', count: 2, amount: 180000 },
    { period: '2026-06-01', count: 1, amount: 70000 },
    { period: '2026-07-01', count: 1, amount: 125000 },
    { period: '2026-09-01', count: 2, amount: 160000 },
    { period: '2026-11-01', count: 2, amount: 190000 },
  ],
};

export const PREVIEW_SHORT_DATE_RANGE = {
  earliest: '2026-12-24',
  latest: '2026-12-30',
  span_days: 6,
};

export const PREVIEW_SHORT_ACTIVITY_CHART = {
  granularity: 'day',
  stats: { max_amount: 702324.19, max_count: 25 },
  data: [
    { period: '2026-12-24', count: 1, amount: 0 },
    { period: '2026-12-27', count: 1, amount: 3000 },
    { period: '2026-12-28', count: 20, amount: 702324.19 },
    { period: '2026-12-29', count: 25, amount: 0 },
    { period: '2026-12-30', count: 1, amount: 365611.2 },
  ],
};

export const PREVIEW_SHORT_PAYMENTS_CHART = {
  granularity: 'day',
  stats: { max_amount: 420000, total_amount: 455000 },
  data: [
    { period: '2026-12-27', count: 1, amount: 35000 },
    { period: '2026-12-28', count: 2, amount: 420000 },
  ],
};

export const PREVIEW_MULTI_YEAR_DATE_RANGE = {
  earliest: '2016-01-15',
  latest: '2026-11-30',
  span_days: 3972,
};

export const PREVIEW_MULTI_YEAR_ACTIVITY_CHART = {
  granularity: 'year',
  stats: { max_amount: 520000, max_count: 14 },
  data: [
    { period: '2016', count: 2, amount: 75000 },
    { period: '2017', count: 4, amount: 180000 },
    { period: '2018', count: 3, amount: 120000 },
    { period: '2019', count: 6, amount: 260000 },
    { period: '2020', count: 5, amount: 210000 },
    { period: '2021', count: 7, amount: 340000 },
    { period: '2022', count: 4, amount: 150000 },
    { period: '2023', count: 9, amount: 410000 },
    { period: '2024', count: 11, amount: 480000 },
    { period: '2025', count: 14, amount: 520000 },
    { period: '2026', count: 8, amount: 390000 },
  ],
};

export const PREVIEW_MULTI_YEAR_PAYMENTS_CHART = {
  granularity: 'year',
  stats: { max_amount: 390000, total_amount: 1980000 },
  data: [
    { period: '2016', count: 1, amount: 45000 },
    { period: '2017', count: 1, amount: 90000 },
    { period: '2018', count: 1, amount: 120000 },
    { period: '2019', count: 2, amount: 180000 },
    { period: '2020', count: 1, amount: 150000 },
    { period: '2021', count: 2, amount: 240000 },
    { period: '2022', count: 1, amount: 110000 },
    { period: '2023', count: 2, amount: 280000 },
    { period: '2024', count: 2, amount: 310000 },
    { period: '2025', count: 2, amount: 390000 },
    { period: '2026', count: 1, amount: 265000 },
  ],
};

export const PREVIEW_ORGANIZATION = {
  name: 'Δήμος Παραδείγματος',
  metadata: { category: 'Δήμος', status: 'Ενεργός' },
};

export const PREVIEW_SIGNER_ENTITY = {
  name: 'Μαρία Παπαδοπούλου',
  metadata: {
    total_organizations: 2,
    total_positions: 3,
    organizations: [
      {
        organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
        decision_count: 8,
        positions: [
          {
            uid: 'p1',
            label: 'Διευθύντρια Οικονομικών Υπηρεσιών',
            unit: 'Διεύθυνση Οικονομικών',
            status: 'active',
          },
          {
            uid: 'p2',
            label: 'Προϊσταμένη',
            unit: 'Τμήμα Προμηθειών',
            status: 'inactive',
          },
        ],
        latest_decision: '2026-11-18',
      },
      {
        organization: { uid: '200', label: 'Περιφέρεια Αττικής' },
        decision_count: 3,
        positions: [
          {
            uid: 'p3',
            label: 'Μέλος Επιτροπής',
            unit: null,
            status: 'active',
          },
        ],
        latest_decision: '2026-10-02',
      },
    ],
  },
};

export const buildDateRangePayload = ({
  entity,
  hasData = true,
  message,
  dateRange = PREVIEW_DATE_RANGE,
  activityChart = PREVIEW_ACTIVITY_CHART,
  paymentsChart = PREVIEW_PAYMENTS_CHART,
} = {}) => ({
  has_data: hasData,
  ...(message ? { message } : {}),
  ...(entity ? { entity } : {}),
  date_range: hasData ? dateRange : null,
  activity_chart: hasData ? activityChart : null,
  payments_chart: hasData ? paymentsChart : null,
});

const AI_ANALYSES = [
  {
    id: 1,
    status: 'COMPLETED',
    model_used: 'preview/model',
    cost_usd: 0.0021,
    completed_at: '2026-11-18T12:10:00Z',
    summary: 'Preview AI summary for visual inspection of the expanded state.',
  },
];

const makeDecision = ({
  id,
  ada,
  subject,
  issue_date,
  amount,
  organization,
  mainRecipient,
  entities,
  oneLiner,
}) => ({
  id,
  ada,
  subject,
  issue_date,
  amount,
  decision_total_amount: amount,
  decision_type: { uid: 'Δ1', label: 'Κανονική απόφαση' },
  organization,
  signers: [{ uid: 's1', first_name: 'Μαρία', last_name: 'Παπαδοπούλου' }],
  one_liner: oneLiner,
  ai_analyses: AI_ANALYSES,
  has_document_content: true,
  entities,
  entity_count: entities.length,
  main_recipient: mainRecipient,
});

export const PREVIEW_DECISIONS = [
  makeDecision({
    id: 101,
    ada: 'ΑΔΑ-PREVIEW-101',
    subject: 'Προμήθεια εξοπλισμού για το δίκτυο τηλεθέρμανσης',
    issue_date: '2026-11-18',
    amount: 125000,
    organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
    mainRecipient: { afm: '094123456', name: 'Τεχνική Εταιρεία Α.Ε.', entity_type: 'company' },
    oneLiner: 'Προμήθεια εξοπλισμού αξίας €125.000 από τον Δήμο Παραδείγματος.',
    entities: [
      makeEntity('094123456', 'Τεχνική Εταιρεία Α.Ε.', 'sponsor', 125000),
      makeEntity('800123456', 'Δήμος Παραδείγματος', 'org', 0),
    ],
  }),
  makeDecision({
    id: 102,
    ada: 'ΑΔΑ-PREVIEW-102',
    subject: 'Χρηματοδότηση προγράμματος περιβαλλοντικών δράσεων',
    issue_date: '2026-11-12',
    amount: 540000,
    organization: { uid: '200', label: 'Περιφέρεια Αττικής' },
    mainRecipient: { afm: '111000111', name: 'Όμιλος Πράσινης Ανάπτυξης', entity_type: 'company' },
    oneLiner: 'Χρηματοδότηση οκτώ φορέων για περιβαλλοντικές δράσεις.',
    entities: [
      makeEntity('111000111', 'Όμιλος Πράσινης Ανάπτυξης', 'sponsor', 210000, 2),
      makeEntity('111000112', 'Δίκτυο Δήμων Αττικής', 'creditor', 120000),
      makeEntity('111000113', 'Ίδρυμα Προστασίας Δασών', 'sponsor', 90000),
      makeEntity('111000114', 'Σύλλογος Καθαρών Ακτών', 'creditor', 60000),
      makeEntity('111000115', 'Εταιρεία Ανακύκλωσης', 'sponsor', 30000),
      makeEntity('111000116', 'Ερευνητικό Κέντρο', 'grantee', 20000),
      makeEntity('111000117', 'Τοπική Ομάδα Δράσης', 'grantee', 10000),
      makeEntity('800123456', 'Περιφέρεια Αττικής', 'org', 0),
    ],
  }),
  makeDecision({
    id: 103,
    ada: 'ΑΔΑ-PREVIEW-103',
    subject: 'Σύμβαση συντήρησης δημοτικών κτιρίων',
    issue_date: '2026-10-28',
    amount: 86000,
    organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
    mainRecipient: { afm: '094123456', name: 'Τεχνική Εταιρεία Α.Ε.', entity_type: 'company' },
    oneLiner: null,
    entities: [
      makeEntity('094123456', 'Τεχνική Εταιρεία Α.Ε.', 'sponsor', 86000),
    ],
  }),
  makeDecision({
    id: 104,
    ada: 'ΑΔΑ-PREVIEW-104',
    subject: 'Έγκριση πίστωσης για πρόγραμμα ενεργειακής αναβάθμισης σχολικών κτιρίων',
    issue_date: '2026-09-30',
    amount: 2875000,
    organization: {
      uid: '300',
      label: 'Οργανισμός Διαχείρισης Ευρωπαϊκών Προγραμμάτων Τοπικής Αυτοδιοίκησης',
    },
    mainRecipient: {
      afm: '099000001',
      name: 'Κοινοπραξία Τεχνικών και Ενεργειακών Έργων Μεγάλης Κλίμακας Α.Ε.',
      entity_type: 'company',
    },
    oneLiner:
      'Ενεργειακή αναβάθμιση σχολικών κτιρίων με πολλαπλούς δικαιούχους και τεχνικούς συμβούλους.',
    entities: [
      makeEntity(
        '099000001',
        'Κοινοπραξία Τεχνικών και Ενεργειακών Έργων Μεγάλης Κλίμακας Α.Ε.',
        'sponsor',
        1500000,
        3,
      ),
      makeEntity('099000002', 'Σύμβουλοι Μηχανικοί Υποδομών Α.Ε.', 'creditor', 875000),
      makeEntity('099000003', 'Ειδικός Σύμβουλος Ενεργειακής Απόδοσης', 'grantee', 500000),
    ],
  }),
  makeDecision({
    id: 105,
    ada: 'ΑΔΑ-PREVIEW-105',
    subject: 'Αναγνώριση οφειλής',
    issue_date: '2026-09-02',
    amount: 0,
    organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
    mainRecipient: null,
    oneLiner: null,
    entities: [],
  }),
];

export const PREVIEW_DECISION_TYPES = [
  { uid: 'Δ1', label: 'Κανονική απόφαση' },
  { uid: 'Δ2', label: 'Έγκριση δαπάνης' },
  { uid: 'Δ3', label: 'Σύμβαση' },
];

export const PREVIEW_STATISTICS = {
  entity: PREVIEW_ORGANIZATION,
  summary: {
    decisions: { total_count: 18, avg_amount: 84500 },
    financial: {
      primary_amount: 1521000,
      has_discrepancy: false,
      discrepancy_percentage: 0,
    },
  },
  period: { days_count: 333, start_date: '2026-01-01', end_date: '2026-11-30' },
  organizations_count: 4,
};

export const PREVIEW_SIGNER_STATISTICS = {
  ...PREVIEW_STATISTICS,
  entity: PREVIEW_SIGNER_ENTITY,
  summary: {
    decisions: { total_count: 11, avg_amount: 74200 },
    financial: {
      primary_amount: 816200,
      has_discrepancy: true,
      discrepancy_percentage: 4.2,
    },
  },
};

export const PREVIEW_TEMPORAL_STATISTICS = {
  summary: {
    decisions: { total_count: 12, avg_amount: 96000 },
    financial: {
      primary_amount: 1152000,
      has_discrepancy: false,
      discrepancy_percentage: 0,
    },
  },
  period: { days_count: 1, start_date: '2026-11-18', end_date: '2026-11-18' },
  organizations_count: 3,
};

export const PREVIEW_AFM_ENTITY = {
  afm: '094123456',
  name: 'Τεχνική Εταιρεία Α.Ε.',
  total_appearances: 24,
  first_seen: '2024-03-12',
  last_seen: '2026-11-18',
  gemi_lookup_attempted: true,
  gemi_lookup_success: true,
  gemi_companies_count: 1,
  queue_status: null,
};

export const PREVIEW_AFM_ENTITY_NO_GEMI = {
  ...PREVIEW_AFM_ENTITY,
  gemi_lookup_attempted: false,
  gemi_lookup_success: false,
  gemi_companies_count: 0,
  queue_status: null,
};

export const PREVIEW_COMPANY = {
  afm: '094123456',
  ar_gemi: '012345678000',
  co_name_el: 'Τεχνική Εταιρεία Α.Ε.',
  co_names_en: ['TECHNIKI ETAIREIA S.A.'],
  co_titles_el: ['Τεχνική Εταιρεία'],
  legal_type_name: 'Α.Ε.',
  status_name: 'Ενεργή',
  incorporation_date: '2008-04-17',
  last_status_change: '2025-02-03',
  street: 'Οδός Παραδείγματος',
  street_number: '12',
  city: 'Αθήνα',
  zip_code: '105 57',
  municipality_name: 'Αθηναίων',
  prefecture_name: 'Αττικής',
  email: 'info@example.invalid',
  url: 'https://example.invalid',
  gemi_office_name: 'ΓΕΜΗ Αθηνών',
  branch_gemi_numbers: ['001', '002'],
  objective: 'Κατασκευή και συντήρηση τεχνικών έργων και δημοσίων υποδομών.',
  persons: [
    {
      person_name: 'Μαρία Παπαδοπούλου',
      role: 'Διαχειρίστρια',
      date_from: '2015-01-01',
      date_to: null,
      is_representative_alone: true,
      is_representative_in_common: false,
    },
    {
      person_name: 'Γιώργος Νικολάου',
      role: 'Μέλος Δ.Σ.',
      date_from: '2020-06-01',
      date_to: null,
      is_representative_alone: false,
      is_representative_in_common: true,
    },
  ],
  capital: [
    {
      capital_stock: 120000,
      currency: 'Euro',
      ecsokefalaiikes: 0,
      eggiitikes: 0,
    },
  ],
  stocks: [
    { stock_type: 'Κοινές', amount: 12000, nominal_price: 10 },
  ],
  activities: [
    {
      activity_id: '41.20',
      activity_name: 'Κατασκευή κτιρίων',
      activity_type: 'Κύρια',
      date_from: '2008-04-17',
      date_to: null,
    },
    {
      activity_id: '43.21',
      activity_name: 'Ηλεκτρολογικές εγκαταστάσεις',
      activity_type: 'Δευτερεύουσα',
      date_from: '2012-01-10',
      date_to: null,
    },
  ],
};

export const PREVIEW_AFM_STATISTICS = {
  period: { days_count: 333, start_date: '2026-01-01', end_date: '2026-11-30' },
  summary: {
    decisions: {
      total_count: 24,
      total_amount: 2145000,
      avg_amount: 89375,
    },
    financial: {
      primary_amount: 2145000,
      has_discrepancy: false,
      discrepancy_percentage: 0,
    },
    organizations_count: 7,
  },
  unique_roles: 3,
  entity: PREVIEW_AFM_ENTITY,
};

export const PREVIEW_TOP_PAIRS = [
  {
    organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
    entity: { afm: '094123456', name: 'Τεχνική Εταιρεία Α.Ε.', entity_type: 'company' },
    total_amount: 125000,
    decision_count: 4,
  },
  {
    organization: { uid: '200', label: 'Περιφέρεια Αττικής' },
    entity: { afm: '111000111', name: 'Όμιλος Πράσινης Ανάπτυξης', entity_type: 'company' },
    total_amount: 540000,
    decision_count: 2,
  },
  {
    organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
    entity: { afm: '099000001', name: 'Κοινοπραξία Τεχνικών Έργων Α.Ε.', entity_type: 'company' },
    total_amount: 2875000,
    decision_count: 6,
  },
  {
    organization: { uid: '300', label: 'Οργανισμός Διαχείρισης Προγραμμάτων' },
    entity: { afm: '094123456', name: 'Τεχνική Εταιρεία Α.Ε.', entity_type: 'company' },
    total_amount: 86000,
    decision_count: 3,
  },
  {
    organization: { uid: '200', label: 'Περιφέρεια Αττικής' },
    entity: { afm: '111000113', name: 'Ίδρυμα Προστασίας Δασών', entity_type: 'company' },
    total_amount: 90000,
    decision_count: 1,
  },
  {
    organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
    entity: { afm: '111000112', name: 'Δίκτυο Δήμων Αττικής', entity_type: 'company' },
    total_amount: 120000,
    decision_count: 2,
  },
  {
    organization: { uid: '300', label: 'Οργανισμός Διαχείρισης Προγραμμάτων' },
    entity: { afm: '099000002', name: 'Σύμβουλοι Μηχανικοί Υποδομών Α.Ε.', entity_type: 'company' },
    total_amount: 875000,
    decision_count: 1,
  },
  {
    organization: { uid: '200', label: 'Περιφέρεια Αττικής' },
    entity: { afm: '111000114', name: 'Σύλλογος Καθαρών Ακτών', entity_type: 'company' },
    total_amount: 60000,
    decision_count: 1,
  },
];

export const PREVIEW_TOP_PAIRS_GENERAL = PREVIEW_TOP_PAIRS.map((pair) => ({
  organization_uid: pair.organization.uid,
  organization_label: pair.organization.label,
  entity_afm: pair.entity.afm,
  entity_name: pair.entity.name,
  entity_type: pair.entity.entity_type,
  total_amount: pair.total_amount,
  decision_count: pair.decision_count,
}));

export const PREVIEW_TOP_ORGANIZATIONS = [
  { organization_uid: '100', organization_label: 'Δήμος Παραδείγματος', total_amount: 125000, decision_count: 4 },
  { organization_uid: '200', organization_label: 'Περιφέρεια Αττικής', total_amount: 540000, decision_count: 2 },
  { organization_uid: '300', organization_label: 'Οργανισμός Διαχείρισης Προγραμμάτων', total_amount: 86000, decision_count: 3 },
  { organization_uid: '400', organization_label: 'Αποκεντρωμένη Διοίκηση Αττικής', total_amount: 42000, decision_count: 1 },
];

export const PREVIEW_TOP_ENTITIES = [
  { entity_afm: '094123456', entity_name: 'Τεχνική Εταιρεία Α.Ε.', entity_type: 'company', total_amount: 125000, decision_count: 4 },
  { entity_afm: '111000111', entity_name: 'Όμιλος Πράσινης Ανάπτυξης', entity_type: 'company', total_amount: 540000, decision_count: 2 },
  { entity_afm: '099000001', entity_name: 'Κοινοπραξία Τεχνικών Έργων Α.Ε.', entity_type: 'company', total_amount: 2875000, decision_count: 6 },
  { entity_afm: '111000113', entity_name: 'Ίδρυμα Προστασίας Δασών', entity_type: 'company', total_amount: 90000, decision_count: 1 },
];

export const PREVIEW_HOMEPAGE_DECISIONS = PREVIEW_DECISIONS.map((decision) => ({
  ...decision,
  organization: decision.organization,
  main_recipient: decision.main_recipient,
}));

export const PREVIEW_ORGANIZATIONS = [
  { uid: '100', label: 'Δήμος Παραδείγματος', count: 12, total_amount: 612000 },
  { uid: '200', label: 'Περιφέρεια Αττικής', count: 9, total_amount: 940000 },
  { uid: '300', label: 'Οργανισμός Διαχείρισης Προγραμμάτων', count: 7, total_amount: 2875000 },
  { uid: '400', label: 'Αποκεντρωμένη Διοίκηση Αττικής', count: 4, total_amount: 210000 },
  { uid: '500', label: 'Δήμος Δειγματικού Δήμου', count: 3, total_amount: 96000 },
];

export const PREVIEW_BANDED_RECEIVERS = [
  { entity_afm: '094123456', entity_name: 'Τεχνική Εταιρεία Α.Ε.', decision_count: 4, banded_amount_sum: 128000 },
  { entity_afm: '111000111', entity_name: 'Όμιλος Πράσινης Ανάπτυξης', decision_count: 3, banded_amount_sum: 105000 },
  { entity_afm: '099000001', entity_name: 'Κοινοπραξία Τεχνικών Έργων Α.Ε.', decision_count: 2, banded_amount_sum: 72000 },
  { entity_afm: '111000112', entity_name: 'Δίκτυο Δήμων Αττικής', decision_count: 2, banded_amount_sum: 68000 },
];

export const PREVIEW_BANDED_GIVERS = [
  { organization_uid: '100', organization_label: 'Δήμος Παραδείγματος', decision_count: 5, banded_amount_sum: 152000 },
  { organization_uid: '200', organization_label: 'Περιφέρεια Αττικής', decision_count: 3, banded_amount_sum: 102000 },
  { organization_uid: '300', organization_label: 'Οργανισμός Διαχείρισης Προγραμμάτων', decision_count: 2, banded_amount_sum: 74000 },
];

export const PREVIEW_RELATIONSHIP_STATISTICS = {
  total_decisions: 6,
  total_amount: 412000,
  avg_amount: 68667,
  decisions_with_amounts: 6,
  decision_total_amount: 412000,
};

export const PREVIEW_PROCESSES = [
  {
    slug: 'amounts',
    name: 'Ποσά',
    description: 'Monetary amounts found in the document text.',
    color: '#2f855a',
    methods: ['regex'],
  },
  {
    slug: 'afms',
    name: 'ΑΦΜ',
    description: 'Tax identification numbers found in the document text.',
    color: '#2b6cb0',
    methods: ['regex'],
  },
];

const DOCUMENT_TEXT =
  'Το ποσό της σύμβασης ανέρχεται σε 125.000,00 ευρώ και ο ανάδοχος είναι η Τεχνική Εταιρεία Α.Ε. με ΑΦΜ 094123456.';

const findSpan = (text) => {
  const start = DOCUMENT_TEXT.indexOf(text);
  return { start, end: start + text.length };
};

export const PREVIEW_DOCUMENT_CONTENT = {
  status: 'COMPLETED',
  raw_text: DOCUMENT_TEXT,
  character_count: DOCUMENT_TEXT.length,
  page_count: 1,
  extraction_provider: 'PYMUPDF',
  extraction_date: '2026-11-18T12:00:00Z',
  processing_time_ms: 42,
  runs: [
    {
      id: 1,
      process: 'amounts',
      method: 'regex',
      version: 1,
      status: 'COMPLETED',
      spans: [findSpan('125.000,00')],
    },
    {
      id: 2,
      process: 'afms',
      method: 'regex',
      version: 1,
      status: 'COMPLETED',
      spans: [findSpan('094123456')],
    },
  ],
  resolution: {
    applied_runs: [{ process: 'amounts', method: 'regex', version: 1 }],
  },
};

export const PREVIEW_AI_MODELS = [
  {
    id: 'preview/fast',
    name: 'Preview Fast',
    context_length: 128000,
    pricing: { prompt: 0.25, completion: 1.2 },
  },
  {
    id: 'preview/deep',
    name: 'Preview Deep',
    context_length: 256000,
    pricing: { prompt: 1.1, completion: 4.4 },
  },
];

export const PREVIEW_DECISION_RELATIONSHIPS = [
  {
    role: 'sponsor',
    entity: { afm: '094123456', name: 'Τεχνική Εταιρεία Α.Ε.', entity_type: 'company' },
    total_amount: 125000,
    occurrences: 1,
    parent_key_paths: ['preview'],
  },
  {
    role: 'creditor',
    entity: { afm: '111000112', name: 'Δίκτυο Δήμων Αττικής', entity_type: 'company' },
    total_amount: 45000,
    occurrences: 1,
    parent_key_paths: ['preview'],
  },
];

export const PREVIEW_RELATED_DECISIONS = PREVIEW_DECISIONS.slice(1, 4).map((decision) => ({
  id: decision.id,
  ada: decision.ada,
  subject: decision.subject,
  amount: decision.amount,
  issue_date: decision.issue_date,
  decision_type: decision.decision_type,
}));

export const PREVIEW_DECISION_DETAIL = {
  ...PREVIEW_DECISIONS[0],
  status: 'PUBLISHED',
  version_id: 'v1',
  protocol_number: '12345',
  publish_timestamp: '2026-11-19T10:00:00Z',
  submission_timestamp: '2026-11-18T09:00:00Z',
  financial_year: 2026,
  currency: 'EUR',
  recorded_amount: 125000,
  default_one_liner: { id: 501, one_liner: 'Προμήθεια εξοπλισμού αξίας €125.000 από τον Δήμο Παραδείγματος.' },
  one_liners: [
    {
      id: 501,
      attempt: 2,
      status: 'COMPLETED',
      model: 'preview/fast',
      one_liner: 'Προμήθεια εξοπλισμού αξίας €125.000 από τον Δήμο Παραδείγματος.',
      prompt_kind: 'full',
      extraction_provider: 'PYMUPDF',
      cost_usd: 0.0012,
      completed_at: '2026-11-18T12:00:00Z',
    },
    {
      id: 502,
      attempt: 1,
      status: 'COMPLETED',
      model: 'preview/fast',
      one_liner: 'Προμήθεια εξοπλισμού τηλεθέρμανσης από τον Δήμο Παραδείγματος.',
      prompt_kind: 'full',
      extraction_provider: 'PYMUPDF',
      cost_usd: 0.001,
      completed_at: '2026-11-18T11:30:00Z',
    },
  ],
  diavgeia_doc_url: 'https://example.invalid/preview-document',
  diavgeia_page_url: 'https://example.invalid/preview-page',
  document_url: null,
  attachments: [
    {
      filename: 'preview-attachment.pdf',
      description: 'Attachment preview',
      mime_type: 'application/pdf',
      attachment_id: 'att-1',
      checksum: 'abc123',
    },
  ],
  document_checksum: null,
  units: [{ uid: 'unit-1', label: 'Διεύθυνση Οικονομικών Υπηρεσιών' }],
};
