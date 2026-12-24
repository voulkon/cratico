import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import apiClient from '../api/client';
import { getDecisionAIStatus, getModelPreference } from '../api/aiApi';
import { createAdaptivePoller } from '../utils/adaptivePolling';
import OneLinerAttemptsCard from '../components/OneLinerAttemptsCard';
import AnnotatedText from '../components/AnnotatedText';
import TopBarSlot from '../components/TopBarSlot';
import { useTranslation } from '../contexts/TranslationContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import './DecisionDetailPage.css';
import '../components/StatCard.css';
import '../components/StatisticsGrid.css';
import EntityDisplay from '../components/EntityDisplay';
import { formatAmount, formatDate } from '../utils/dateUtils';
import { getHeroAmount, showInvalidAmountHero } from '../utils/decisionUtils';
import { useDecisionAI } from '../hooks/useDecisionAI';
import { useTextProcesses } from '../hooks/useTextProcesses';
import { useAuth } from '../contexts/AuthContext';
import CollapsibleCard from '../components/CollapsibleCard';
import {
  CalendarIcon,
  DocumentTypeIcon,
  OrganizationIcon,
  ChartIcon,
  UsersIcon,
  UserIcon,
  LinkIcon,
  FileIcon,
  BookOpenIcon,
  GlobeIcon,
  PaperclipIcon,
  SearchIcon,
  EyeIcon,
  DownloadIcon,
  PlayIcon,
  InfoIcon,
  LoaderIcon,
  AlertIcon
} from '../components/Icons';

const HERO_COUNTERPARTS_PREVIEW = 4;

const DecisionDetailPage = () => {
  const { ada: id } = useParams();
  const navigate = useNavigate();
  const { t } = useTranslation();

  const [decision, setDecision] = useState(null);
  useDocumentTitle(decision?.subject || `Decision ${id}`);
  const [entityRelationships, setEntityRelationships] = useState([]);
  const [relatedDecisions, setRelatedDecisions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showAllCounterparts, setShowAllCounterparts] = useState(false);

 // Document content (inline)
  const [docContent, setDocContent] = useState(null);       // raw_text when COMPLETED
  const [docStatus, setDocStatus] = useState(null);          // PENDING | PROCESSING | COMPLETED | FAILED | NOT_FOUND
  const [docMeta, setDocMeta] = useState(null);              // { character_count, page_count, extraction_provider, ... }
  const [docLoading, setDocLoading] = useState(false);       // fetching content
  const [docRequesting, setDocRequesting] = useState(false); // requesting extraction
  const pollRef = useRef(null);
  const oneLinerWaitTimeoutRef = useRef(null);
  const oneLinerBaselineIdsRef = useRef(null);
  const oneLinerLastInFlightRef = useRef(false);

  const fetchDocumentContent = useCallback(async () => {
    try {
      setDocLoading(true);
      const response = await apiClient.get(`/decisions/${id}/content/?include=spans`);
      const data = response.data;
      setDocStatus(data.status);
      if (data.status === 'COMPLETED' && data.raw_text) {
        setDocContent(data.raw_text);
        setDocMeta({
          character_count: data.character_count,
          page_count: data.page_count,
          extraction_provider: data.extraction_provider,
          extraction_date: data.extraction_date,
          processing_time_ms: data.processing_time_ms,
        });
        // Capture text-process runs + resolution (for annotated view)
        setProcessRuns(data.runs || []);
        setProcessResolution(data.resolution || null);
      } else {
        setDocContent(null);
        setDocMeta(null);
        setProcessRuns([]);
        setProcessResolution(null);
      }
    } catch (err) {
      console.error('Error fetching document content:', err);
      setDocStatus('ERROR');
      setDocContent(null);
    } finally {
      setDocLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  // Initial fetch + polling while extraction is in flight
  useEffect(() => {
    fetchDocumentContent();

    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
    // eslint-disable-next-line no-restricted-syntax
  }, [fetchDocumentContent]);

  useEffect(() => {
    if (docStatus === 'PENDING' || docStatus === 'PROCESSING') {
      if (pollRef.current) clearInterval(pollRef.current);
      pollRef.current = setInterval(fetchDocumentContent, 4000);
    } else {
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
    }
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
    // eslint-disable-next-line no-restricted-syntax
  }, [docStatus, fetchDocumentContent]);

  const fetchDecisionData = useCallback(async (silent = false) => {
    try {
      if (!silent) setLoading(true);

      const decisionResponse = await apiClient.get(`/decisions/${id}/`);
      setDecision(decisionResponse.data);

      const entitiesResponse = await apiClient.get(`/decisions/${id}/entities/`);
      setEntityRelationships(entitiesResponse.data.relationships);

      const relatedResponse = await apiClient.get(`/decisions/${id}/related/`);
      setRelatedDecisions(relatedResponse.data.results);

    } catch (err) {
      console.error('Error fetching decision data:', err);
      setError(err.response?.data?.error || err.message);
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    fetchDecisionData();
    // eslint-disable-next-line no-restricted-syntax
  }, [fetchDecisionData]);

  const { requestExtraction, requestAmountVerification, requestOneLiner } = useDecisionAI(decision, fetchDecisionData);

  // One-liner attempts history (all attempts, newest first)
  const oneLinerAttempts = useMemo(
    () => decision?.one_liners || [],
    [decision]
  );
  const oneLinerRunning = oneLinerAttempts.some(
    (a) => a.status === 'RUNNING' || a.status === 'PENDING'
  );

  const {
    viewMode, setViewMode,
    processRuns, setProcessRuns,
    setProcessResolution,
    processList,
    activeProcesses, toggleProcess,
    handleRunProcess,
  } = useTextProcesses(id, fetchDocumentContent);

  const [oneLinerRequesting, setOneLinerRequesting] = useState(false);
  const [oneLinerAwaiting, setOneLinerAwaiting] = useState(false);
  const [skipAiConfirmation, setSkipAiConfirmation] = useState(false);

  useEffect(() => () => {
    if (oneLinerWaitTimeoutRef.current) clearTimeout(oneLinerWaitTimeoutRef.current);
  }, []);

  const { isLoaded, isSignedIn } = useAuth();
  useEffect(() => {
    if (!isLoaded || !isSignedIn) return undefined;
    let cancelled = false;
    getModelPreference()
      .then((pref) => {
        if (!cancelled) setSkipAiConfirmation(!!pref?.skip_ai_confirmation);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [isLoaded, isSignedIn]);

  const stopOneLinerAwait = useCallback(() => {
    if (oneLinerWaitTimeoutRef.current) {
      clearTimeout(oneLinerWaitTimeoutRef.current);
      oneLinerWaitTimeoutRef.current = null;
    }
    oneLinerBaselineIdsRef.current = null;
    setOneLinerAwaiting(false);
  }, []);

  // Poll the lightweight status endpoint while a one-liner is in flight,
  // then fetch the full decision once it reaches a terminal state.
  const shouldPollOneLiner = oneLinerAwaiting || oneLinerRunning;
  useEffect(() => {
    if (!shouldPollOneLiner) return undefined;

    return createAdaptivePoller({
      intervals: [2000, 5000, 10000],
      maxDurationMs: 120000,
      poll: async () => {
        let statusData;
        try {
          statusData = await getDecisionAIStatus(id);
        } catch {
          return true;
        }

        const attempts = statusData?.one_liners || [];
        const inFlight = !!statusData?.one_liner_in_flight;
        const baseline = oneLinerBaselineIdsRef.current;
        const newAttempts = baseline
          ? attempts.filter((a) => !baseline.has(a.id))
          : attempts;
        const hasNewTerminal = newAttempts.some(
          (a) => a.status === 'COMPLETED' || a.status === 'FAILED'
        );
        const runningNow =
          inFlight ||
          newAttempts.some(
            (a) => a.status === 'RUNNING' || a.status === 'PENDING'
          );

        if (runningNow && !oneLinerLastInFlightRef.current) {
          oneLinerLastInFlightRef.current = true;
          fetchDecisionData(true);
        } else if (!runningNow) {
          oneLinerLastInFlightRef.current = false;
        }

        if (baseline) {
          if (hasNewTerminal && !runningNow) {
            stopOneLinerAwait();
            fetchDecisionData(true);
            return false;
          }
          return true;
        }

        if (!inFlight) {
          fetchDecisionData(true);
          return false;
        }
        return true;
      },
    });
    // eslint-disable-next-line no-restricted-syntax
  }, [shouldPollOneLiner, id, fetchDecisionData, stopOneLinerAwait]);

  const handleRequestContent = async () => {
    try {
      setDocRequesting(true);
      await requestExtraction();
      // Immediately poll — the backend just queued the task
      setDocStatus('PENDING');
    } catch (err) {
      alert(typeof err === 'string' ? err : t('decisionDetail.extractionFailed'));
    } finally {
      setDocRequesting(false);
    }
  };

  const handleRequestOneLiner = async (force = false) => {
    try {
      setOneLinerRequesting(true);
      oneLinerBaselineIdsRef.current = new Set(oneLinerAttempts.map((a) => a.id));
      oneLinerLastInFlightRef.current = false;
      setOneLinerAwaiting(true);
      if (oneLinerWaitTimeoutRef.current) {
        clearTimeout(oneLinerWaitTimeoutRef.current);
      }
      oneLinerWaitTimeoutRef.current = setTimeout(stopOneLinerAwait, 120000);
      const result = await requestOneLiner(force);
      if (result?.status === 'already_completed') {
        stopOneLinerAwait();
      }
      // Refresh immediately; polling covers the gap before the task creates
      // its PENDING/RUNNING attempt row.
      fetchDecisionData(true);
    } catch (err) {
      stopOneLinerAwait();
      alert(typeof err === 'string' ? err : t('decisionDetail.oneLinerFailed', 'Η δημιουργία σύνοψης απέτυχε'));
    } finally {
      setOneLinerRequesting(false);
    }
  };

 // Amount verification
  const [verifyingAmount, setVerifyingAmount] = useState(false);
  const [verifyResult, setVerifyResult] = useState(null); // 'corrected' | 'ok' | null

  const handleVerifyAmount = async () => {
    try {
      setVerifyingAmount(true);
      setVerifyResult(null);
      await requestAmountVerification(false);

      // Poll silently (no full-page spinner). Stop as soon as we see the
      // corrected state change, otherwise after a few attempts report "ok".
      const hadCorrection = !!decision?.has_corrected_amounts;
      let attempts = 0;
      const poll = setInterval(async () => {
        attempts += 1;
        const resp = await apiClient.get(`/decisions/${id}/`);
        const d = resp.data;
        if (d.has_corrected_amounts && !hadCorrection) {
          clearInterval(poll);
          setDecision(d);
          setVerifyResult('corrected');
          setVerifyingAmount(false);
        } else if (attempts >= 6) {
          clearInterval(poll);
          setDecision(d);
          setVerifyResult('ok');
          setVerifyingAmount(false);
        }
      }, 2500);
    } catch (err) {
      setVerifyingAmount(false);
      alert(typeof err === 'string' ? err : 'Amount verification failed');
    }
  };

  // Counterpart entities for the hero stack: merge relationships across roles
  // by AFM, drop the issuing organization (role=org), largest amounts first.
  const counterpartEntities = useMemo(() => {
    if (!entityRelationships || !entityRelationships.length) return [];

    const grouped = new Map();
    entityRelationships.forEach((rel) => {
      if ((rel.role || '').toLowerCase() === 'org') return;
      const afm = rel.entity?.afm;
      const key = afm || `${rel.entity?.name || ''}-${rel.role || ''}`;
      const existing = grouped.get(key);
      if (existing) {
        existing.total_amount = (existing.total_amount || 0) + (rel.total_amount || 0);
        existing.occurrences = (existing.occurrences || 1) + (rel.occurrences || 1);
        return;
      }
      grouped.set(key, {
        ...rel,
        total_amount: rel.total_amount || 0,
        occurrences: rel.occurrences || 1,
      });
    });

    return Array.from(grouped.values()).sort(
      (a, b) => (b.total_amount || 0) - (a.total_amount || 0)
    );
  }, [entityRelationships]);

  if (loading) {
    return (
      <>
        <TopBarSlot>
          <div className="entity-header-topbar">
            <span className="entity-title-topbar">{t('decisionDetail.loadingDecision')}</span>
            <span className="entity-subtitle-topbar">ADA: {id}</span>
          </div>
        </TopBarSlot>
        <div className="loading-container">
          <h2>{t('decisionDetail.loadingDecision')}</h2>
          <div className="spinner"></div>
        </div>
      </>
    );
  }

  if (error) {
    return (
      <div className="error-container">
        <h2>{t('decisionDetail.errorLoadingDecision')}</h2>
        <p>{error}</p>
        <button onClick={() => navigate(-1)} className="back-button">
          {t('common.goBack')}
        </button>
      </div>
    );
  }

  if (!decision) {
    return (
      <div className="not-found-container">
        <h2>{t('decisionDetail.decisionNotFound')}</h2>
        <p>{t('decisionDetail.decisionNotFoundMessage', { id })}</p>
        <button onClick={() => navigate(-1)} className="back-button">
          {t('common.goBack')}
        </button>
      </div>
    );
  }

  const heroAmount = getHeroAmount(decision);
  const invalidAmountOnly = showInvalidAmountHero(decision);
  const invalidReason = decision.invalid_amount_reason;
  const recovery = decision.counterpart_recovery;
  const hasRecoveryNote =
    !!recovery && (recovery.status === 'APPLIED' || recovery.status === 'NEEDS_REVIEW');
  const selfCounterpartText =
    decision.has_self_counterpart && recovery?.status !== 'NEEDS_REVIEW'
      ? t('decisionDetail.selfCounterpartNote', {
          value: decision.self_counterpart_afm || 'N/A',
        })
      : null;
  const recoveryAriaLabel =
    recovery?.status === 'APPLIED'
      ? t('decisionDetail.counterpartRecoveredNote', {
          recovered: recovery.recovered_afm || 'N/A',
          original: recovery.original_afm || 'N/A',
        })
      : recovery?.status === 'NEEDS_REVIEW'
        ? t('decisionDetail.counterpartRecoveryReviewNote')
        : '';
  const recoveryNoteContent =
    recovery?.status === 'APPLIED' ? (
      <>
        <p>{recoveryAriaLabel}</p>
        {recovery.confidence != null && (
          <p className="counterpart-recovery-meta">
            {t('decisionDetail.counterpartRecoveredConfidence', {
              method: recovery.method || 'N/A',
              percentage: Math.round(recovery.confidence * 100),
            })}
          </p>
        )}
        {recovery.evidence && (
          <p
            className="counterpart-recovery-evidence"
            title={recovery.evidence}
          >
            “{recovery.evidence.length > 120
              ? `${recovery.evidence.slice(0, 120)}…`
              : recovery.evidence}”
          </p>
        )}
      </>
    ) : recovery?.status === 'NEEDS_REVIEW' ? (
      <>
        <p>{recoveryAriaLabel}</p>
        {recovery.candidates && recovery.candidates.length > 0 && (
          <>
            <p className="counterpart-recovery-candidates-title">
              {t('decisionDetail.counterpartRecoveryCandidatesTitle')}
            </p>
            <ul className="counterpart-recovery-candidates">
              {recovery.candidates.map((candidate) => (
                <li key={candidate.afm}>
                  {candidate.exists_in_db && candidate.name ? (
                    <Link to={`/entity/afm/${candidate.afm}`}>
                      {`${candidate.afm} - ${candidate.name}`}
                    </Link>
                  ) : (
                    <span>
                      {candidate.name
                        ? `${candidate.afm} - ${candidate.name}`
                        : candidate.afm}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </>
    ) : null;
  const formattedRecordedAmount = formatAmount(
    decision.recorded_amount ?? decision.amount
  );
  const invalidExplanation =
    invalidReason === 'afm_as_amount'
      ? t('decisionDetail.amountInvalidAfm', {
          value: decision.invalid_amount_value || 'N/A',
        })
      : invalidReason === 'kae_as_amount'
        ? t('decisionDetail.amountInvalidKae', {
            value: decision.invalid_amount_value || 'N/A',
          })
        : t('decisionDetail.amountNotInText');
  const invalidRecorded =
    invalidReason === 'amount_not_in_text'
      ? t('decisionDetail.amountUnconfirmedRecorded', {
          recorded: formattedRecordedAmount,
        })
      : t('decisionDetail.amountInvalidRecorded', {
          recorded: formattedRecordedAmount,
        });
  const invalidAmountNote = decision.has_invalid_amount
    ? invalidReason === 'afm_as_amount'
      ? t('decisionDetail.amountInvalidAfm', {
          value: decision.invalid_amount_value || 'N/A',
        })
      : t('decisionDetail.amountInvalidKae', {
          value: decision.invalid_amount_value || 'N/A',
        })
    : null;
  const hasDocumentActions =
    !!decision.diavgeia_doc_url ||
    !!decision.document_url ||
    !!decision.diavgeia_page_url;
  const hasDateFacts = !!(
    decision.publish_timestamp || decision.submission_timestamp
  );
  const visibleCounterparts = showAllCounterparts
    ? counterpartEntities
    : counterpartEntities.slice(0, HERO_COUNTERPARTS_PREVIEW);
  const hasDocumentExtras =
    (decision.attachments && decision.attachments.length > 0) ||
    !!decision.document_checksum ||
    (decision.attachments || []).some((a) => a.checksum);

  return (
    <div className="decision-detail-page">
      {/* Top-bar decision header (rendered via TopBarSlot portal) —
          always keeps the current decision visible in the fixed top bar */}
      <TopBarSlot>
        <div className="entity-header-topbar">
          <span className="entity-title-topbar">{decision.subject}</span>
          {decision.ada && (
            <span className="entity-subtitle-topbar">
              {decision.diavgeia_page_url ? (
                <a
                  className="entity-subtitle-topbar-link"
                  href={decision.diavgeia_page_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={t('decisionDetail.viewOnDiavgeiaTooltip')}
                >
                  {decision.ada}
                </a>
              ) : (
                decision.ada
              )}
            </span>
          )}
        </div>
      </TopBarSlot>

      {/* Header Section — centered */}
      <div className="decision-header">
        <div className="breadcrumb">
          <button onClick={() => navigate(-1)} className="breadcrumb-link">
            {t('navigation.back')}
          </button>
          <span className="breadcrumb-separator">•</span>
          <span>{t('decisionDetail.decisionDetails')}</span>
        </div>

        <h1 className="decision-title">{decision.subject}</h1>

        {/* Current one-liner sits right under the title */}
        <OneLinerAttemptsCard
          variant="summary"
          attempts={oneLinerAttempts}
          defaultOneLinerId={decision.default_one_liner?.id}
          onRegenerate={() => handleRequestOneLiner(true)}
          requesting={oneLinerRequesting}
          skipConfirmation={skipAiConfirmation}
        />

        {hasDocumentActions && (
          <div
            className="document-actions"
            role="group"
            aria-label={t('decisionDetail.documents')}
          >
            {decision.diavgeia_doc_url && (
              <button
                className="document-link"
                onClick={() => window.open(decision.diavgeia_doc_url, '_blank')}
                title={t('decisionDetail.viewOriginalDocumentTooltip')}
                aria-label={t('decisionDetail.viewDocument')}
              >
                <EyeIcon size={15} />
                <span className="document-link-label">{t('decisionDetail.viewDocument')}</span>
              </button>
            )}

            {decision.document_url && (
              <button
                className="document-link"
                onClick={() => window.open(decision.document_url, '_blank')}
                title={t('decisionDetail.downloadDocumentTooltip')}
                aria-label={t('decisionDetail.downloadDocument')}
              >
                <DownloadIcon size={15} />
                <span className="document-link-label">{t('decisionDetail.downloadDocument')}</span>
              </button>
            )}

            {decision.diavgeia_page_url && (
              <button
                className="document-link"
                onClick={() => window.open(decision.diavgeia_page_url, '_blank')}
                title={t('decisionDetail.viewOnDiavgeiaTooltip')}
                aria-label={t('decisionDetail.viewOnDiavgeia')}
              >
                <GlobeIcon size={15} />
                <span className="document-link-label">{t('decisionDetail.viewOnDiavgeia')}</span>
              </button>
            )}
          </div>
        )}
      </div>

      {/* Hero stack: issuing organization → amount → counterparts */}
      <div className="decision-hero">
        {decision.organization && (
          <div className="hero-org">
            <OrganizationIcon size={14} />
            <button
              className="hero-org-link"
              onClick={() => navigate(`/entity/organization/${decision.organization.uid}`)}
              title={t('decisionDetail.viewOrganizationDetails')}
            >
              {decision.organization.label}
            </button>
          </div>
        )}

        {/* The recorded amount cannot be trusted: it is a counterpart VAT
            number (ΑΦΜ) / budget code (ΚΑΕ) mis-recorded in the amount field,
            or it does not appear in the document at all. A corrected amount,
            when present, takes precedence (see below). */}
        {invalidAmountOnly ? (
          <div className="amount-hero amount-hero-invalid">
            <div className="hero-amount-row">
              <span className="amount-hero-value amount-invalid">
                {invalidReason === 'amount_not_in_text'
                  ? t('decisionDetail.amountUnconfirmedTitle')
                  : t('decisionDetail.amountInvalidTitle')}
              </span>
              <span
                className="hero-note-trigger hero-note-trigger--error"
                tabIndex={0}
                aria-label={invalidExplanation}
              >
                <AlertIcon size={15} />
                <div className="hero-popover">
                  <p>{invalidExplanation}</p>
                  <p className="amount-invalid-recorded">{invalidRecorded}</p>
                </div>
              </span>
            </div>
          </div>
        ) : heroAmount.value != null && (
          <div className="amount-hero">
            <div className="hero-amount-row">
              <span className="amount-hero-value">
                {formatAmount(heroAmount.value)}
                {heroAmount.isCorrected && (
                  <span
                    className="amount-corrected-badge"
                    tabIndex={0}
                    aria-label={t('decisionDetail.amountCorrected')}
                  >
                    <InfoIcon size={14} />
                    <div className="hero-popover">
                      {t('decisionDetail.amountCorrectedHint', {
                        original: formatAmount(heroAmount.original),
                        corrected: formatAmount(heroAmount.value),
                      })}
                    </div>
                  </span>
                )}
              </span>

              {/* A corrected amount can coexist with a flagged (non-monetary)
                  field: the corrected total is real, but one recorded field is
                  not money and is excluded from it. */}
              {invalidAmountNote && (
                <span
                  className="hero-note-trigger hero-note-trigger--error"
                  tabIndex={0}
                  aria-label={invalidAmountNote}
                >
                  <AlertIcon size={14} />
                  <div className="hero-popover">
                    <p>{invalidAmountNote}</p>
                  </div>
                </span>
              )}

              <button
                type="button"
                className="hero-verify-btn"
                onClick={handleVerifyAmount}
                disabled={verifyingAmount}
                title={verifyingAmount
                  ? t('decisionDetail.verifying')
                  : t('decisionDetail.verifyAmount')}
                aria-label={verifyingAmount
                  ? t('decisionDetail.verifying')
                  : t('decisionDetail.verifyAmount')}
              >
                {verifyingAmount
                  ? <LoaderIcon className="hero-spin" size={14} />
                  : <SearchIcon size={14} />}
              </button>
            </div>

            <div className="amount-hero-meta">
              {decision.currency && decision.currency !== 'EUR' && (
                <span>{decision.currency}</span>
              )}
              {decision.financial_year && (
                <span>
                  {t('decisionDetail.financialYear')} {decision.financial_year}
                </span>
              )}
            </div>

            {verifyResult === 'ok' && !decision.has_corrected_amounts && (
              <span className="verify-result-text">
                {t('decisionDetail.verifyNoDiscrepancy')}
              </span>
            )}
            {verifyResult === 'corrected' && (
              <span className="verify-result-text">
                {t('decisionDetail.verifyCorrected')}
              </span>
            )}
          </div>
        )}

        {(counterpartEntities.length > 0 || selfCounterpartText || hasRecoveryNote) && (
          <div className="hero-counterparts">
            {counterpartEntities.length > 0 && (
              <>
                <span className="hero-counterparts-arrow" aria-hidden="true">→</span>
                <span className="hero-counterparts-list">
                  {visibleCounterparts.map((rel, idx) => (
                    <React.Fragment key={`${rel.entity?.afm || 'entity'}-${idx}`}>
                      {idx > 0 && (
                        <span className="hero-counterparts-sep" aria-hidden="true">·</span>
                      )}
                      <button
                        className="hero-counterpart-link"
                        onClick={() => rel.entity?.afm && navigate(`/entity/afm/${rel.entity.afm}`)}
                        title={t('decisionDetail.viewEntityDetails')}
                      >
                        <span className="hero-counterpart-name">
                          {rel.entity?.name || `AFM: ${rel.entity?.afm || '—'}`}
                        </span>
                        {rel.total_amount > 0 && (
                          <span className="hero-counterpart-amount">
                            {formatAmount(rel.total_amount)}
                          </span>
                        )}
                      </button>
                    </React.Fragment>
                  ))}
                  {counterpartEntities.length > HERO_COUNTERPARTS_PREVIEW && (
                    <button
                      className="hero-counterparts-toggle"
                      onClick={() => setShowAllCounterparts((value) => !value)}
                    >
                      {showAllCounterparts
                        ? t('decisionCard.showFewerCounterparts')
                        : t('decisionCard.showAllCounterparts', {
                            count: counterpartEntities.length,
                          })}
                    </button>
                  )}
                </span>
              </>
            )}

            {/* Self-as-counterpart: the counterpart is the issuing org itself. */}
            {selfCounterpartText && (
              <span
                className="hero-note-trigger hero-note-trigger--warning"
                tabIndex={0}
                aria-label={selfCounterpartText}
              >
                <AlertIcon size={14} />
                <div className="hero-popover">
                  <p>{selfCounterpartText}</p>
                </div>
              </span>
            )}

            {hasRecoveryNote && (
              <span
                className={`hero-note-trigger ${
                  recovery.status === 'APPLIED'
                    ? 'hero-note-trigger--success'
                    : 'hero-note-trigger--warning'
                }`}
                tabIndex={0}
                aria-label={recoveryAriaLabel}
              >
                <InfoIcon size={14} />
                <div className="hero-popover">{recoveryNoteContent}</div>
              </span>
            )}
          </div>
        )}
      </div>

      {/* Core Information — compact icon strip; secondary dates on hover */}
      <div className="decision-facts">
        <span
          className={`fact-item${hasDateFacts ? ' fact-dates' : ''}`}
          tabIndex={hasDateFacts ? 0 : undefined}
          title={hasDateFacts ? undefined : t('decisionDetail.timeline')}
          aria-label={`${t('decisionDetail.timeline')}: ${formatDate(decision.issue_date)}`}
        >
          <CalendarIcon size={14} />
          <strong>{formatDate(decision.issue_date)}</strong>
          {hasDateFacts && (
            <div className="hero-popover fact-popover">
              {decision.publish_timestamp && (
                <div className="metadata-row">
                  <span className="metadata-key">{t('decisionDetail.published')}</span>
                  <span className="metadata-value">
                    {formatDate(decision.publish_timestamp)}
                  </span>
                </div>
              )}
              {decision.submission_timestamp && (
                <div className="metadata-row">
                  <span className="metadata-key">{t('decisionDetail.submitted')}</span>
                  <span className="metadata-value">
                    {formatDate(decision.submission_timestamp)}
                  </span>
                </div>
              )}
            </div>
          )}
        </span>
        <span
          className="fact-item"
          title={t('decisionDetail.decisionType')}
          aria-label={`${t('decisionDetail.decisionType')}: ${
            decision.decision_type
              ? decision.decision_type.label
              : t('decisionDetail.typeNotSpecified')
          }`}
        >
          <DocumentTypeIcon size={14} />
          <strong>
            {decision.decision_type
              ? decision.decision_type.label
              : t('decisionDetail.typeNotSpecified')}
          </strong>
        </span>
      </div>

      {/* Document Content (collapsible, with polling) */}
      <CollapsibleCard
        title={
          <span className="doc-content-title">
            <BookOpenIcon size={16} /> {t('decisionDetail.documentContent')}
          </span>
        }
        subtitle={
          docStatus === 'COMPLETED' && docMeta ? (
            <span className="doc-content-subtitle">
              {t('decisionDetail.documentContentMeta', {
                chars: docMeta.character_count?.toLocaleString() || '?',
                pages: docMeta.page_count ?? '?',
                provider: docMeta.extraction_provider || '?',
              })}
              {docMeta.processing_time_ms && ` · ${docMeta.processing_time_ms}ms`}
            </span>
          ) : null
        }
        badge={
          docStatus === 'COMPLETED' ? (
            <span className="doc-content-badge">✓</span>
          ) : docStatus === 'PENDING' || docStatus === 'PROCESSING' ? (
            <div className="spinner" style={{ width: 16, height: 16, borderWidth: 2 }} />
          ) : docStatus === 'FAILED' ? (
            <AlertIcon size={14} />
          ) : null
        }
        defaultOpen={docStatus === 'COMPLETED'}
        className="document-content-collapsible"
      >
        {docLoading && !docContent && docStatus !== 'COMPLETED' ? (
          <div className="document-content-placeholder">
            <div className="spinner" />
            <p>{t('common.loading')}</p>
          </div>
        ) : docStatus === 'COMPLETED' && docContent ? (
          <>
            <div className="doc-toolbar">
              <div className="view-toggle" role="group">
                <button
                  type="button"
                  className={viewMode === 'rendered' ? 'active' : ''}
                  aria-pressed={viewMode === 'rendered'}
                  onClick={() => setViewMode('rendered')}
                >
                  {t('decisionDetail.viewRendered')}
                </button>
                <button
                  type="button"
                  className={viewMode === 'annotated' ? 'active' : ''}
                  aria-pressed={viewMode === 'annotated'}
                  onClick={() => setViewMode('annotated')}
                >
                  {t('decisionDetail.viewAnnotated')}
                </button>
              </div>

              {/* Process controls — per-process toggle buttons */}
              {viewMode === 'annotated' && (
                <div className="process-controls">
                  {processList.map(p => {
                    const hasRun = processRuns.some(
                      r => r.process === p.slug && r.status === 'COMPLETED'
                    );
                    const isRunning = processRuns.some(
                      r => r.process === p.slug && (r.status === 'PENDING' || r.status === 'RUNNING')
                    );
                    const isOn = activeProcesses.has(p.slug);
                    const swatchColor = p.color || '#757575';

                    return (
                      <button
                        key={p.slug}
                        className={`process-toggle-btn${isOn ? ' process-toggle-btn--on' : ''}`}
                        onClick={() => {
                          if (!hasRun && !isRunning) {
                            handleRunProcess(p.slug);
                          } else if (hasRun) {
                            toggleProcess(p.slug);
                          }
                        }}
                        disabled={isRunning}
                        title={p.description || p.name}
                      >
                        <span
                          className="process-toggle-swatch"
                          style={{ backgroundColor: swatchColor }}
                        />
                        {p.name}
                        {isRunning ? (
                          <span className="process-toggle-spinner" />
                        ) : !hasRun ? (
                          <span className="process-toggle-run" title={`Run ${p.name}`}>
                            <PlayIcon size={10} />
                          </span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Content: annotated or rendered */}
            {viewMode === 'annotated' ? (
              <AnnotatedText
                rawText={docContent}
                runs={processRuns}
                activeProcesses={activeProcesses}
                processList={processList}
              />
            ) : (
              <div className="document-content-body">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {docContent}
                </ReactMarkdown>
              </div>
            )}
          </>
        ) : docStatus === 'PENDING' || docStatus === 'PROCESSING' ? (
          <div className="document-content-placeholder">
            <div className="spinner" />
            <p>{t('decisionDetail.documentContentExtractionInProgress')}</p>
          </div>
        ) : docStatus === 'FAILED' ? (
          <div className="document-content-placeholder">
            <AlertIcon size={28} />
            <p>{t('decisionDetail.documentContentExtractionFailed', { error: '' })}</p>
            <button
              className="document-link document-content-retry"
              onClick={handleRequestContent}
              disabled={docRequesting}
            >
              {docRequesting ? <LoaderIcon className="icon-spin" size={14} /> : <BookOpenIcon size={14} />}
              {' '}{t('decisionDetail.documentContentRequestExtraction')}
            </button>
          </div>
        ) : docStatus === 'NOT_FOUND' ? (
          <div className="document-content-placeholder">
            <BookOpenIcon size={28} />
            <p>{t('decisionDetail.documentContentNotRequested')}</p>
            <button
              className="document-link document-content-retry"
              onClick={handleRequestContent}
              disabled={docRequesting}
            >
              {docRequesting ? <LoaderIcon className="icon-spin" size={14} /> : <BookOpenIcon size={14} />}
              {' '}{t('decisionDetail.documentContentRequestExtraction')}
            </button>
          </div>
        ) : (
          <div className="document-content-placeholder">
            <p>{t('decisionDetail.documentContentNotAvailable')}</p>
            <button
              className="document-link document-content-retry"
              onClick={handleRequestContent}
              disabled={docRequesting}
            >
              {docRequesting ? <LoaderIcon className="icon-spin" size={14} /> : <BookOpenIcon size={14} />}
              {' '}{t('decisionDetail.documentContentRequestExtraction')}
            </button>
          </div>
        )}
      </CollapsibleCard>

      {/* Older one-liner attempts — scrolled to below the document content;
          returns null when there is no history */}
      <OneLinerAttemptsCard
        variant="history"
        attempts={oneLinerAttempts}
        defaultOneLinerId={decision.default_one_liner?.id}
        onRegenerate={() => handleRequestOneLiner(true)}
        requesting={oneLinerRequesting}
        skipConfirmation={skipAiConfirmation}
      />

      {/* Organizational Context — stat cards (Organization / Signers / Units) */}
      <div className="section-block">
        <h3 className="section-heading">
          <OrganizationIcon size={20} /> {t('decisionDetail.organizationalContext')}
        </h3>
        <div className="statistics-grid decision-org-grid">
          {decision.organization && (
            <div className="stat-card">
              <h3 className="stat-title">
                <OrganizationIcon size={16} /> {t('decisionDetail.organizationLabel')}
              </h3>
              <div className="org-card-values">
                <button
                  className="org-card-link"
                  onClick={() => navigate(`/entity/organization/${decision.organization.uid}`)}
                  title={t('decisionDetail.viewOrganizationDetails')}
                >
                  {decision.organization.label}
                </button>
              </div>
              <button
                className="org-chart-link"
                onClick={() => navigate(`/organizations?uid=${decision.organization.uid}`)}
                title={t('decisionDetail.viewOrganizationChart')}
              >
                <ChartIcon size={14} /> {t('decisionDetail.viewOrgChart')}
              </button>
            </div>
          )}

          {decision.signers && decision.signers.length > 0 && (
            <div className="stat-card">
              <h3 className="stat-title">
                <UsersIcon size={16} /> {t('decisionDetail.signersLabel')}
              </h3>
              <div className="org-card-values">
                {decision.signers.map(signer => (
                  <button
                    key={signer.uid}
                    className="org-card-link"
                    onClick={() => navigate(`/entity/signer/${signer.uid}`)}
                    title={t('decisionDetail.viewSignerDetails')}
                  >
                    <UserIcon size={14} /> {signer.first_name} {signer.last_name}
                  </button>
                ))}
              </div>
            </div>
          )}

          {decision.units && decision.units.length > 0 && (
            <div className="stat-card">
              <h3 className="stat-title">
                <OrganizationIcon size={16} /> {t('decisionDetail.unitsLabel')}
              </h3>
              <div className="org-card-values">
                {decision.units.map(unit => (
                  <button
                    key={unit.uid}
                    className="org-card-link"
                    onClick={() => navigate(`/entity/unit/${unit.uid}`)}
                    title={t('decisionDetail.viewUnitDetails')}
                  >
                    {unit.label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Entity Relationships */}
      {entityRelationships && entityRelationships.length > 0 && (
        <div className="section-block entities-section">
          <h3 className="section-heading">
            <LinkIcon size={20} /> {t('decisionDetail.relatedEntities')}
          </h3>
          <p className="section-description">
            {t('decisionDetail.relatedEntitiesDescription')}
          </p>
          <EntityDisplay
            entityRelationships={entityRelationships}
            showRoleBadge={false}
            compact={false}
            showCompanies={false}
          />
        </div>
      )}

      {/* Documents — attachments and checksums (action pills live near the title) */}
      {hasDocumentExtras && (
        <div className="section-block document-section">
          <h3 className="section-heading">
            <FileIcon size={20} /> {t('decisionDetail.documents')}
          </h3>

          {decision.attachments && decision.attachments.length > 0 && (
            <div className="attachments-list">
              <h4><PaperclipIcon size={16} /> {t('decisionDetail.attachments', { count: decision.attachments.length })}</h4>
              {decision.attachments.map((attachment, index) => {
                const attachmentUrl = decision.ada && attachment.attachment_id
                  ? `https://diavgeia.gov.gr/luminapi/api/decisions/${decision.ada}/attachments/${attachment.attachment_id}/document`
                  : null;
                return (
                  <div key={index} className="attachment-item">
                    <span className="attachment-icon"><PaperclipIcon size={14} /></span>
                    {attachmentUrl ? (
                      <a
                        className="attachment-name attachment-link"
                        href={attachmentUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        title={t('decisionDetail.downloadAttachmentTooltip', { filename: attachment.filename })}
                      >
                        {attachment.filename}
                      </a>
                    ) : (
                      <span className="attachment-name">{attachment.filename}</span>
                    )}
                    {attachment.description && (
                      <span className="attachment-description">{attachment.description}</span>
                    )}
                    <span className="attachment-type">({attachment.mime_type})</span>
                  </div>
                );
              })}
            </div>
          )}

          {(decision.document_checksum || (decision.attachments || []).some(a => a.checksum)) && (
            <details className="document-debug-details">
              <summary>{t('decisionDetail.technicalDetails')}</summary>
              <div className="document-debug-body">
                {decision.document_checksum && (
                  <p><strong>{t('decisionDetail.documentChecksum')}:</strong> <code>{decision.document_checksum}</code></p>
                )}
                {(decision.attachments || []).filter(a => a.checksum).map((a, i) => (
                  <p key={i}>
                    <strong>{a.filename}:</strong> <code>{a.checksum}</code>
                  </p>
                ))}
              </div>
            </details>
          )}
        </div>
      )}

      {/* Related Decisions */}
      {relatedDecisions && relatedDecisions.length > 0 && (
        <div className="section-block related-decisions">
          <h3 className="section-heading">
            <SearchIcon size={20} /> {t('decisionDetail.relatedDecisions')}
          </h3>
          <p className="section-description">
            {t('decisionDetail.relatedDecisionsDescription')}
          </p>
          <div className="related-grid">
            {relatedDecisions.slice(0, 6).map(related => (
              <button
                key={related.id}
                className="clickable-entity related-decision"
                onClick={() => navigate(`/decision/${related.id}`)}
                title={t('decisionDetail.viewRelatedDecision')}
              >
                <div className="related-header">
                  <span className="related-ada">{related.ada}</span>
                  {related.amount != null && (
                    <span className="related-amount">
                      {formatAmount(related.amount)}
                    </span>
                  )}
                </div>
                <div className="related-subject">
                  {related.subject.length > 120
                    ? related.subject.substring(0, 120) + '...'
                    : related.subject
                  }
                </div>
                <div className="related-meta">
                  {formatDate(related.issue_date)}
                  {related.decision_type && (
                    <span> • {related.decision_type.label}</span>
                  )}
                </div>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

export default DecisionDetailPage;
