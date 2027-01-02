import React, { useState, useEffect } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { CheckCircle, XCircle } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { useAuthConfig } from '../contexts/AuthConfigContext';
import { useTheme } from '../contexts/ThemeContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import './VerifyEmailPage.css';

/**
 * Email Verification Page
 * Handles the email verification flow when users click the link in their verification email
 */
function VerifyEmailPage() {
  useDocumentTitle('Verify Email');
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { verifyEmail, checkVerificationToken } = useAuth();
  const { minPasswordLength } = useAuthConfig();
  const [status, setStatus] = useState('checking'); // 'checking', 'password', 'verifying', 'success', 'error'
  const [token, setToken] = useState(null);
  const [maskedEmail, setMaskedEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const finishSuccess = (successMessage) => {
    setStatus('success');
    setMessage(successMessage || 'Email verified successfully! Redirecting...');
    setTimeout(() => {
      navigate('/');
    }, 2000);
  };

  useEffect(() => {
    // Tokens arrive in the URL fragment (not sent to servers/logs); keep the
    // query-param fallback for links sent before the fragment migration.
    const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ''));
    const rawToken = hashParams.get('token') || searchParams.get('token');

    if (rawToken && window.location.hash) {
      window.history.replaceState(null, '', window.location.pathname);
    }

    if (!rawToken) {
      setStatus('error');
      setError('No verification token provided. Please check your email for the verification link.');
      return;
    }

    setToken(rawToken);

    let cancelled = false;

    const run = async () => {
      const check = await checkVerificationToken(rawToken);
      if (cancelled) return;

      if (!check.success) {
        setStatus('error');
        setError(check.error || 'This verification link is invalid or has expired.');
        return;
      }

      if (check.passwordRequired) {
        setMaskedEmail(check.email || '');
        setStatus('password');
        return;
      }

      // Account is already verified: finish without asking for a password.
      const result = await verifyEmail(rawToken);
      if (cancelled) return;

      if (result.success) {
        finishSuccess(result.message);
      } else {
        setStatus('error');
        setError(result.error || 'Failed to verify email.');
      }
    };

    run();

    return () => {
      cancelled = true;
    };
  }, [searchParams, verifyEmail, checkVerificationToken]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (password !== confirmPassword) {
      setError('Passwords do not match');
      return;
    }

    if (password.length < minPasswordLength) {
      setError(`Password must be at least ${minPasswordLength} characters long`);
      return;
    }

    setSubmitting(true);
    setStatus('verifying');

    const result = await verifyEmail(token, password);
    setSubmitting(false);

    if (result.success) {
      finishSuccess(result.message);
    } else {
      setStatus('password');
      setError(result.error || 'Failed to verify email.');
    }
  };

  return (
    <div className="verify-email-page">
      <div className="verify-email-container">
        {(status === 'checking' || status === 'verifying') && (
          <div className="verify-status">
            <div className="spinner"></div>
            <h1>Verifying Your Email</h1>
            <p>Please wait while we verify your email address...</p>
          </div>
        )}

        {status === 'password' && (
          <div className="verify-status">
            <h1>Set Your Password</h1>
            <p>
              Confirm your email{maskedEmail ? ` (${maskedEmail})` : ''} by choosing a
              password. This is the password you will use to sign in.
            </p>
            <form className="verify-password-form" onSubmit={handleSubmit}>
              {error && <div className="verify-form-error">{error}</div>}
              <div className="verify-form-field">
                <label htmlFor="verifyPassword">Password</label>
                <input
                  id="verifyPassword"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={`Enter password (min ${minPasswordLength} characters)`}
                  required
                  autoComplete="new-password"
                  disabled={submitting}
                  autoFocus
                  minLength={minPasswordLength}
                />
              </div>
              <div className="verify-form-field">
                <label htmlFor="verifyConfirmPassword">Confirm Password</label>
                <input
                  id="verifyConfirmPassword"
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Confirm password"
                  required
                  autoComplete="new-password"
                  disabled={submitting}
                  minLength={minPasswordLength}
                />
              </div>
              <button type="submit" className="verify-button" disabled={submitting}>
                {submitting ? 'Verifying...' : 'Verify Email'}
              </button>
            </form>
          </div>
        )}

        {status === 'success' && (
          <div className="verify-status success">
            <CheckCircle className="icon" size={64} strokeWidth={2} />
            <h1>Email Verified!</h1>
            <p>{message}</p>
            <button
              onClick={() => navigate('/')}
              className="verify-button"
            >
              Go to Home
            </button>
          </div>
        )}

        {status === 'error' && (
          <div className="verify-status error">
            <XCircle className="icon" size={64} strokeWidth={2} />
            <h1>Verification Failed</h1>
            <p>{error}</p>
            <div className="error-actions">
              <button
                onClick={() => navigate('/')}
                className="verify-button"
              >
                Go to Home
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default VerifyEmailPage;
