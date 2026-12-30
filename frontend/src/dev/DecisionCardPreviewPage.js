import React, { useState } from 'react';
import DecisionCard from '../components/DecisionCard';
import DecisionList from '../components/DecisionList';
import DecisionsToolbar from '../components/DecisionsToolbar';
import { formatAmount } from '../utils/format';
import './DecisionCardPreviewPage.css';

const entity = (afm, name, role, total_amount, occurrences = 1) => ({
  role,
  entity: { afm, name },
  total_amount,
  occurrences,
  parent_key_paths: ['preview'],
});

const BASE_AI_ANALYSES = [
  {
    id: 1,
    status: 'COMPLETED',
    model_used: 'preview/model',
    cost_usd: 0.0021,
    summary: 'Preview AI summary for visual inspection of the expanded state.',
  },
];

const FIXTURES = [
  {
    id: 'standard',
    label: 'Standard decision',
    decision: {
      id: 101,
      ada: 'ΑΔΑ-PREVIEW-101',
      subject: 'Προμήθεια εξοπλισμού για το δίκτυο τηλεθέρμανσης',
      issue_date: '2026-11-18',
      amount: 125000,
      decision_total_amount: 125000,
      decision_type: { uid: 'Δ1', label: 'Κανονική απόφαση' },
      organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
      signers: [
        { uid: 's1', first_name: 'Μαρία', last_name: 'Παπαδοπούλου' },
        { uid: 's2', first_name: 'Γιώργος', last_name: 'Νικολάου' },
      ],
      one_liner: 'Προμήθεια εξοπλισμού αξίας €125.000 από τον Δήμο Παραδείγματος.',
      ai_analyses: BASE_AI_ANALYSES,
      has_document_content: false,
      entities: [
        entity('094123456', 'Τεχνική Εταιρεία Α.Ε.', 'sponsor', 125000),
        entity('800123456', 'Δήμος Παραδείγματος', 'org', 0),
      ],
      entity_count: 2,
    },
  },
  {
    id: 'many-counterparts',
    label: 'Many counterparts',
    decision: {
      id: 102,
      ada: 'ΑΔΑ-PREVIEW-102',
      subject: 'Χρηματοδότηση προγράμματος περιβαλλοντικών δράσεων',
      issue_date: '2026-11-12',
      amount: 540000,
      decision_total_amount: 540000,
      decision_type: { uid: 'Δ2', label: 'Έγκριση δαπάνης' },
      organization: { uid: '200', label: 'Περιφέρεια Αττικής' },
      signers: [{ uid: 's3', first_name: 'Ελένη', last_name: 'Κωνσταντίνου' }],
      one_liner: 'Χρηματοδότηση οκτώ φορέων για περιβαλλοντικές δράσεις.',
      ai_analyses: BASE_AI_ANALYSES,
      has_document_content: false,
      entities: [
        entity('111000111', 'Όμιλος Πράσινης Ανάπτυξης', 'sponsor', 210000, 2),
        entity('111000112', 'Δίκτυο Δήμων Αττικής', 'creditor', 120000),
        entity('111000113', 'Ίδρυμα Προστασίας Δασών', 'sponsor', 90000),
        entity('111000114', 'Σύλλογος Καθαρών Ακτών', 'creditor', 60000),
        entity('111000115', 'Εταιρεία Ανακύκλωσης', 'sponsor', 30000),
        entity('111000116', 'Ερευνητικό Κέντρο', 'grantee', 20000),
        entity('111000117', 'Τοπική Ομάδα Δράσης', 'grantee', 10000),
        entity('111000118', 'Πολιτιστικός Σύλλογος', 'grantee', 5000),
        entity('800123456', 'Περιφέρεια Αττικής', 'org', 0),
      ],
      entity_count: 9,
    },
  },
  {
    id: 'scoped-counterpart',
    label: 'Scoped counterpart',
    decision: {
      id: 103,
      ada: 'ΑΔΑ-PREVIEW-103',
      subject: 'Σύμβαση συντήρησης δημοτικών κτιρίων',
      issue_date: '2026-10-28',
      amount: 86000,
      decision_total_amount: 86000,
      counterpart_amount: 86000,
      counterpart_afm: '094123456',
      decision_type: { uid: 'Δ3', label: 'Σύμβαση' },
      organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
      signers: [{ uid: 's1', first_name: 'Μαρία', last_name: 'Παπαδοπούλου' }],
      one_liner: null,
      ai_analyses: [],
      has_document_content: false,
      entities: [
        entity('094123456', 'Τεχνική Εταιρεία Α.Ε.', 'sponsor', 86000, 1),
      ],
      entity_count: 1,
    },
  },
  {
    id: 'long-content',
    label: 'Long names and text',
    decision: {
      id: 104,
      ada: 'ΑΔΑ-PREVIEW-104',
      subject:
        'Έγκριση πίστωσης για την υλοποίηση προγράμματος ενεργειακής αναβάθμισης σχολικών κτιρίων με πολλαπλούς δικαιούχους και τεχνικούς συμβούλους',
      issue_date: '2026-09-30',
      amount: 2875000,
      decision_total_amount: 2875000,
      decision_type: { uid: 'Δ4', label: 'Εγκριτική απόφαση με πολυετές πρόγραμμα' },
      organization: {
        uid: '300',
        label: 'Οργανισμός Διαχείρισης Ευρωπαϊκών Προγραμμάτων Τοπικής Αυτοδιοίκησης',
      },
      signers: [
        { uid: 's4', first_name: 'Αικατερίνη', last_name: 'Παπαϊωάννου-Μιχαηλίδου' },
        { uid: 's5', first_name: 'Νικόλαος', last_name: 'Γεωργιάδης-Αντωνίου' },
      ],
      one_liner:
        'Ενεργειακή αναβάθμιση σχολικών κτιρίων με πολλαπλούς δικαιούχους και τεχνικούς συμβούλους σε πολλές περιφέρειες.',
      ai_analyses: BASE_AI_ANALYSES,
      has_document_content: false,
      entities: [
        entity('099000001', 'Κοινοπραξία Τεχνικών και Ενεργειακών Έργων Μεγάλης Κλίμακας Α.Ε.', 'sponsor', 1500000, 3),
        entity('099000002', 'Σύμβουλοι Μηχανικοί Υποδομών Α.Ε.', 'creditor', 875000),
        entity('099000003', 'Ειδικός Σύμβουλος Ενεργειακής Απόδοσης', 'grantee', 500000),
        entity('800123456', 'Οργανισμός Διαχείρισης Ευρωπαϊκών Προγραμμάτων', 'org', 0),
      ],
      entity_count: 4,
    },
  },
  {
    id: 'minimal',
    label: 'Minimal decision',
    decision: {
      id: 105,
      ada: 'ΑΔΑ-PREVIEW-105',
      subject: 'Αναγνώριση οφειλής',
      issue_date: '2026-09-02',
      amount: 0,
      decision_total_amount: null,
      decision_type: null,
      organization: { uid: '100', label: 'Δήμος Παραδείγματος' },
      signers: [],
      one_liner: null,
      ai_analyses: [],
      has_document_content: false,
      entities: [],
    },
  },
];

const CONTEXT_OPTIONS = [
  { id: 'standalone', label: 'Standalone' },
  { id: 'list', label: 'Inside DecisionList' },
  { id: 'section', label: 'Inside page section' },
];

const WIDTH_OPTIONS = [
  { id: 'wide', label: 'Desktop' },
  { id: 'mobile', label: 'Mobile' },
];

const DecisionCardPreviewPage = () => {
  const [fixtureId, setFixtureId] = useState(FIXTURES[0].id);
  const [context, setContext] = useState(CONTEXT_OPTIONS[0].id);
  const [width, setWidth] = useState(WIDTH_OPTIONS[0].id);

  const fixture = FIXTURES.find((item) => item.id === fixtureId) || FIXTURES[0];
  const listDecisions = [
    fixture.decision,
    ...FIXTURES.filter((item) => item.id !== fixture.id).map((item) => item.decision),
  ].slice(0, 3);

  const renderPreview = () => {
    if (context === 'standalone') {
      return (
        <DecisionCard
          decision={fixture.decision}
          formatAmount={formatAmount}
          index={0}
          isLastItem
        />
      );
    }

    const list = (
      <DecisionList
        decisions={listDecisions}
        loading={false}
        formatAmount={formatAmount}
        onRefresh={() => {}}
      />
    );

    if (context === 'list') {
      return list;
    }

    return (
      <DecisionsToolbar
        title="Related decisions"
        totalCount={listDecisions.length}
        pagination={{
          current_page: 1,
          page_size: 10,
          total_count: listDecisions.length,
          total_items: listDecisions.length,
        }}
      >
        {list}
      </DecisionsToolbar>
    );
  };

  return (
    <div className="decision-card-preview">
      <div className="decision-card-preview__controls">
        <fieldset className="decision-card-preview__group">
          <legend className="decision-card-preview__legend">Scenario</legend>
          <div className="decision-card-preview__options">
            {FIXTURES.map((option) => (
              <button
                key={option.id}
                type="button"
                className="decision-card-preview__option"
                aria-pressed={fixtureId === option.id}
                onClick={() => setFixtureId(option.id)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="decision-card-preview__group">
          <legend className="decision-card-preview__legend">Context</legend>
          <div className="decision-card-preview__options">
            {CONTEXT_OPTIONS.map((option) => (
              <button
                key={option.id}
                type="button"
                className="decision-card-preview__option"
                aria-pressed={context === option.id}
                onClick={() => setContext(option.id)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="decision-card-preview__group">
          <legend className="decision-card-preview__legend">Viewport</legend>
          <div className="decision-card-preview__options">
            {WIDTH_OPTIONS.map((option) => (
              <button
                key={option.id}
                type="button"
                className="decision-card-preview__option"
                aria-pressed={width === option.id}
                onClick={() => setWidth(option.id)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </fieldset>
      </div>

      <div
        className={`decision-card-preview__stage decision-card-preview__stage--${width}`}
      >
        {renderPreview()}
      </div>
    </div>
  );
};

export default DecisionCardPreviewPage;
