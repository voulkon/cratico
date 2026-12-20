import React, { useState } from 'react';
import DecisionCounterparts from '../components/DecisionCounterparts';
import { formatAmount } from '../utils/format';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import './DecisionCounterpartsPreviewPage.css';

const makeCounterpart = (afm, name, total_amount, occurrences = 1) => ({
  role: 'sponsor',
  entity: { afm, name, entity_type: 'company' },
  total_amount,
  occurrences,
});

const FIXTURES = [
  {
    id: 'many',
    label: 'Many counterparts',
    props: {
      entities: [
        makeCounterpart('111000111', 'Όμιλος Πράσινης Ανάπτυξης', 210000, 2),
        makeCounterpart('111000112', 'Δίκτυο Δήμων Αττικής', 120000),
        makeCounterpart('111000113', 'Ίδρυμα Προστασίας Δασών', 90000),
        makeCounterpart('111000114', 'Σύλλογος Καθαρών Ακτών', 60000),
        makeCounterpart('111000115', 'Εταιρεία Ανακύκλωσης', 30000),
        makeCounterpart('111000116', 'Ερευνητικό Κέντρο', 20000, 3),
        makeCounterpart('111000117', 'Τοπική Ομάδα Δράσης', 10000),
        makeCounterpart('111000118', 'Πολιτιστικός Σύλλογος', 0),
      ],
    },
  },
  {
    id: 'scoped',
    label: 'Scoped counterpart',
    props: {
      entities: [
        makeCounterpart('094123456', 'Τεχνική Εταιρεία Α.Ε.', 86000),
      ],
      counterpartAmount: 86000,
    },
  },
  {
    id: 'summary',
    label: 'Amount summary',
    props: {
      entities: [],
      counterpartAmount: 125000,
      viewedCounterpart: {
        entity: { afm: '094123456', name: 'Τεχνική Εταιρεία Α.Ε.' },
      },
    },
  },
  {
    id: 'main-recipient',
    label: 'Main recipient only',
    props: {
      entities: [],
      counterpartAmount: null,
      mainRecipient: {
        entity: { afm: '094123456', name: 'Τεχνική Εταιρεία Α.Ε.' },
      },
    },
  },
  {
    id: 'empty',
    label: 'No recipient data',
    props: {
      entities: [],
      counterpartAmount: null,
      mainRecipient: null,
    },
  },
];

const DecisionCounterpartsPreviewPage = () => {
  const [fixtureId, setFixtureId] = useState(FIXTURES[0].id);
  const [width, setWidth] = useState('wide');
  const [clickedEntity, setClickedEntity] = useState(null);

  const fixture = FIXTURES.find((item) => item.id === fixtureId) || FIXTURES[0];

  return (
    <PreviewShell
      title="Decision counterparts"
      description="DecisionCounterparts fixtures with expandable counterpart lists, amount summaries, and the main-recipient fallback."
      width={width}
      onWidthChange={setWidth}
      controls={
        <PreviewOptions
          legend="Scenario"
          options={FIXTURES}
          value={fixtureId}
          onChange={(id) => {
            setFixtureId(id);
            setClickedEntity(null);
          }}
        />
      }
    >
      <div className="decision-counterparts-preview">
        <div className="decision-counterparts-preview__surface">
          <DecisionCounterparts
            {...fixture.props}
            formatAmount={formatAmount}
            onEntityClick={(afm) => setClickedEntity(afm)}
          />
        </div>
        <p className="decision-counterparts-preview__feedback" role="status">
          {clickedEntity
            ? `Entity click received for AFM ${clickedEntity}`
            : 'Entity click feedback appears here.'}
        </p>
      </div>
    </PreviewShell>
  );
};

export default DecisionCounterpartsPreviewPage;
