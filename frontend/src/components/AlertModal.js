import React, { useEffect, useState } from 'react';
import { useTranslation } from '../contexts/TranslationContext';
import AppDialog from './AppDialog';

const AlertModal = () => {
  const { t } = useTranslation();
  const [alert, setAlert] = useState(null);

  useEffect(() => {
    const handleAlert = (event) => {
      setAlert(event.detail || {});
    };
    window.addEventListener('appAlert', handleAlert);
    return () => window.removeEventListener('appAlert', handleAlert);
  }, []);

  if (!alert) return null;

  const isEmailVerification = alert.code === 'email_verification_required';
  const title = isEmailVerification
    ? t('auth.emailVerificationTitle', 'Verify your email')
    : (alert.title || t('common.error', 'Error'));
  const message = isEmailVerification
    ? t(
        'auth.emailVerificationExplanation',
        'Verify your email address to use AI features with the shared AI key. Check your inbox for the verification link.'
      )
    : alert.message;

  return (
    <AppDialog
      open
      title={title}
      onClose={() => setAlert(null)}
      actions={
        <button
          type="button"
          className="app-dialog-btn app-dialog-btn-primary"
          onClick={() => setAlert(null)}
        >
          {t('common.close', 'Close')}
        </button>
      }
    >
      {message && <p className="app-dialog-message">{message}</p>}
    </AppDialog>
  );
};

export default AlertModal;
