import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from '../contexts/TranslationContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import OrgChartViewer from '../components/org-chart';
import './OrganizationsPage.css';

const OrganizationsPage = () => {
  const { t } = useTranslation();
  useDocumentTitle(t('organizations.title'));

  const [searchParams] = useSearchParams();
  const orgUid = searchParams.get('uid');

  return (
    <div className="organizations-page">
      {orgUid ? (
        <OrgChartViewer key={orgUid} orgUid={orgUid} />
      ) : (
        <p className="organizations-page__empty">
          {t('organizations.noOrganizationSelected')}
        </p>
      )}
    </div>
  );
};

export default OrganizationsPage;
