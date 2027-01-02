import React from 'react';
import { useTranslation } from '../contexts/TranslationContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import './AboutPage.css';

const REPOSITORY_URL = 'https://github.com/voulkon/cratico';
const ISSUES_URL = 'https://github.com/voulkon/cratico/issues';
const DISCUSSIONS_URL = 'https://github.com/voulkon/cratico/discussions';
const DIAVGEIA_URL = 'https://diavgeia.gov.gr';

const AboutPage = () => {
  const { t } = useTranslation();
  useDocumentTitle(t('about.title'));

  return (
    <div className="about-page">
      <article className="about-content">
        <h1 className="about-title">{t('about.title')}</h1>

        <section className="about-section">
          <h2>{t('about.mission.heading')}</h2>
          <p>{t('about.mission.body')}</p>
        </section>

        <section className="about-section">
          <h2>{t('about.whyOpenSource.heading')}</h2>
          <p>
            {t('about.whyOpenSource.lead')}{' '}
            <a href={REPOSITORY_URL} target="_blank" rel="noopener noreferrer">
              {REPOSITORY_URL}
            </a>
            .{' '}
            {t('about.whyOpenSource.body')}
          </p>
        </section>

        <section className="about-section">
          <h2>{t('about.methodology.heading')}</h2>
          <p>
            {t('about.methodology.body')}{' '}
            <a href={DIAVGEIA_URL} target="_blank" rel="noopener noreferrer">
              diavgeia.gov.gr
            </a>
            .
          </p>
        </section>

        <section className="about-section">
          <h2>{t('about.creator.heading')}</h2>
          <p>{t('about.creator.body')}</p>
        </section>

        <section className="about-section">
          <h2>{t('about.links.heading')}</h2>
          <ul className="about-links">
            <li>
              {t('about.links.repository')}:{' '}
              <a href={REPOSITORY_URL} target="_blank" rel="noopener noreferrer">
                {REPOSITORY_URL}
              </a>
            </li>
            <li>
              {t('about.links.issues')}:{' '}
              <a href={ISSUES_URL} target="_blank" rel="noopener noreferrer">
                {ISSUES_URL}
              </a>
            </li>
            <li>
              {t('about.links.discussions')}:{' '}
              <a href={DISCUSSIONS_URL} target="_blank" rel="noopener noreferrer">
                {DISCUSSIONS_URL}
              </a>
            </li>
          </ul>
        </section>
      </article>
    </div>
  );
};

export default AboutPage;
