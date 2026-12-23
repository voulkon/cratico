import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import DjangoPasswordReset from '../components/DjangoPasswordReset';

/**
 * Password Reset Page
 * Handles the password reset link from email
 * URL: /reset-password#token=<reset-token>
 */
function PasswordResetPage() {
  useDocumentTitle('Reset Password');
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [token, setToken] = useState(null);

  useEffect(() => {
    // Tokens arrive in the URL fragment (not sent to servers/logs); keep the
    // query-param fallback for links sent before the fragment migration.
    const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ''));
    const resetToken = hashParams.get('token') || searchParams.get('token');
    if (resetToken && window.location.hash) {
      window.history.replaceState(null, '', window.location.pathname);
    }
    if (!resetToken) {
      // No token provided, redirect to home
      console.error('No reset token provided');
      navigate('/');
    } else {
      setToken(resetToken);
    }
  }, [searchParams, navigate]);

  const handleSuccess = () => {
    // After successful password reset, redirect to home or dashboard
    navigate('/');
  };

  const handleCancel = () => {
    // If user cancels, redirect to home
    navigate('/');
  };

  if (!token) {
    return null; // Will redirect
  }

  return (
    <DjangoPasswordReset
      token={token}
      onSuccess={handleSuccess}
      onCancel={handleCancel}
    />
  );
}

export default PasswordResetPage;
