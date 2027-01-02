import React, { useState, useEffect } from 'react';
import apiClient from '../api/client';
import { useTranslation } from '../contexts/TranslationContext';
import './Footer.css';

const FIXED_LEGAL_TYPES = ['tos', 'privacy', 'cookies'];

/**
 * Footer - Persistent site footer with crawlable navigation links.
 *
 * Always renders the fixed links so crawlers and users see navigation
 * even when the legal API is unavailable. Additional legal document
 * types returned by the API are appended after the fixed links.
 */
const Footer = () => {
  const { t, language } = useTranslation();
  const [docs, setDocs] = useState([]);

  useEffect(() => {
    apiClient
      .get(`/system/legal/?language=${language}`)
      .then((res) => setDocs(Array.isArray(res.data) ? res.data : []))
      .catch(() => setDocs([]));
  }, [language]);

  const extraDocs = docs.filter(
    (doc) => doc && doc.type && !FIXED_LEGAL_TYPES.includes(doc.type)
  );

  return (
    <footer className="site-footer">
      <div className="footer-content">
        <div className="footer-links">
          <a href="/about" className="footer-link">
            {t('footer.about')}
          </a>
          <a href="/legal/tos" className="footer-link">
            {t('footer.terms')}
          </a>
          <a href="/legal/privacy" className="footer-link">
            {t('footer.privacy')}
          </a>
          <a href="/legal/cookies" className="footer-link">
            {t('footer.cookies')}
          </a>
          {extraDocs.map((doc) => (
            <a
              key={doc.type}
              href={`/legal/${doc.type}`}
              className="footer-link"
            >
              {doc.title}
            </a>
          ))}
          <a
            href="https://github.com/voulkon/cratico"
            className="footer-link"
            target="_blank"
            rel="noopener noreferrer"
          >
            {t('footer.github')}
          </a>
        </div>
      </div>
    </footer>
  );
};

export default Footer;
