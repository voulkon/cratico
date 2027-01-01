import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import apiClient from '../api/client';
import { useTranslation } from '../contexts/TranslationContext';
import './Footer.css';

/**
 * Footer - Site footer with dynamically loaded legal links.
 *
 * Fetches available legal document types from the API in the user's
 * selected language and renders them as links.  Add a new document
 * in Django admin and it appears here automatically.
 */
const Footer = () => {
  const { t, language } = useTranslation();
  const [docs, setDocs] = useState([]);

  useEffect(() => {
    apiClient
      .get(`/system/legal/?language=${language}`)
      .then((res) => setDocs(res.data))
      .catch(() => setDocs([]));
  }, [language]);

  return (
    <footer className="site-footer">
      <div className="footer-content">
        <div className="footer-links">
          <a href="/about" className="footer-link">
            {t('about.title')}
          </a>
          {docs.map((doc) => (
            <Link
              key={doc.type}
              to={`/legal/${doc.type}`}
              className="footer-link"
            >
              {doc.title}
            </Link>
          ))}
        </div>
      </div>
    </footer>
  );
};

export default Footer;
