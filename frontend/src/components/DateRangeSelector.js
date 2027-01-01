import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { useDateRange } from '../contexts/DateRangeContext';
import { useTranslation } from '../contexts/TranslationContext';
import { CalendarIcon, CheckIcon, XIcon, AlertIcon, PencilIcon, SearchIcon, ChevronLeft, ChevronRight } from './Icons';
import './DateRangeSelector.css';

const DateRangeSelector = ({ className = '' }) => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const {
    period,
    setPeriod,
    dateRange,
    setCustomRange,
    anchorDate,
    showingPreviousDay,
    anchorHasData,
  } = useDateRange();
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [displayStartDate, setDisplayStartDate] = useState('');
  const [displayEndDate, setDisplayEndDate] = useState('');
  const [validationError, setValidationError] = useState('');
  const startInputRef = useRef(null);
  const endInputRef = useRef(null);
  const periodButtonsRef = useRef(null);
  const periodDragRef = useRef({ active: false, pointerId: null, startX: 0, startScrollLeft: 0, moved: false });
  const suppressPeriodClickRef = useRef(false);
  const [periodScroll, setPeriodScroll] = useState({ left: false, right: false });
  const [editingField, setEditingField] = useState(null);

  const updatePeriodScroll = useCallback(() => {
    const el = periodButtonsRef.current;
    if (!el) return;
    const maxScroll = el.scrollWidth - el.clientWidth;
    const hasOverflow = maxScroll > 2;
    const next = {
      left: hasOverflow && el.scrollLeft > 1,
      right: hasOverflow && maxScroll - el.scrollLeft > 1,
    };
    setPeriodScroll((prev) => (
      prev.left === next.left && prev.right === next.right ? prev : next
    ));
  }, []);

  useEffect(() => {
    const el = periodButtonsRef.current;
    if (!el) return undefined;

    updatePeriodScroll();
    const raf = requestAnimationFrame(updatePeriodScroll);
    el.addEventListener('scroll', updatePeriodScroll, { passive: true });
    window.addEventListener('resize', updatePeriodScroll);
    window.addEventListener('load', updatePeriodScroll);

    let observer;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(updatePeriodScroll);
      observer.observe(el);
      Array.from(el.children).forEach((child) => observer.observe(child));
    }

    const fonts = document.fonts;
    if (fonts && fonts.ready && typeof fonts.ready.then === 'function') {
      fonts.ready.then(updatePeriodScroll).catch(() => {});
    }

    return () => {
      cancelAnimationFrame(raf);
      el.removeEventListener('scroll', updatePeriodScroll);
      window.removeEventListener('resize', updatePeriodScroll);
      window.removeEventListener('load', updatePeriodScroll);
      if (observer) observer.disconnect();
    };
  }, [updatePeriodScroll]);

  const scrollPeriods = (direction) => {
    const el = periodButtonsRef.current;
    if (!el) return;
    const maxScroll = el.scrollWidth - el.clientWidth;
    if (maxScroll <= 2) return;
    const amount = Math.max(Math.round(el.clientWidth * 0.66), 160);
    const target = Math.max(0, Math.min(maxScroll, el.scrollLeft + direction * amount));
    if (Math.abs(target - el.scrollLeft) < 1) return;
    if (typeof el.scrollTo === 'function') {
      el.scrollTo({ left: target, behavior: 'smooth' });
    } else {
      el.scrollLeft = target;
    }
  };

  const handlePeriodPointerDown = (e) => {
    suppressPeriodClickRef.current = false;
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const el = periodButtonsRef.current;
    if (!el || el.scrollWidth <= el.clientWidth) return;
    periodDragRef.current = {
      active: true,
      pointerId: e.pointerId,
      startX: e.clientX,
      startScrollLeft: el.scrollLeft,
      moved: false,
    };
  };

  const handlePeriodPointerMove = (e) => {
    const drag = periodDragRef.current;
    if (!drag.active || drag.pointerId !== e.pointerId) return;
    const el = periodButtonsRef.current;
    if (!el) return;
    const deltaX = e.clientX - drag.startX;
    if (!drag.moved) {
      if (Math.abs(deltaX) < 4) return;
      drag.moved = true;
      if (typeof el.setPointerCapture === 'function') {
        try {
          el.setPointerCapture(e.pointerId);
        } catch (_) {
          // Pointer capture is best-effort.
        }
      }
    }
    el.scrollLeft = drag.startScrollLeft - deltaX;
  };

  const endPeriodDrag = (e) => {
    const drag = periodDragRef.current;
    if (!drag.active) return;
    if (e && drag.pointerId !== e.pointerId) return;
    if (drag.moved) {
      suppressPeriodClickRef.current = true;
      const el = periodButtonsRef.current;
      if (el && typeof el.releasePointerCapture === 'function') {
        try {
          el.releasePointerCapture(drag.pointerId);
        } catch (_) {
          // Pointer capture is best-effort.
        }
      }
    }
    drag.active = false;
    drag.moved = false;
  };

  const handlePeriodClickCapture = (e) => {
    if (!suppressPeriodClickRef.current) return;
    suppressPeriodClickRef.current = false;
    e.preventDefault();
    e.stopPropagation();
  };

  // Format date to DD/MM/YYYY for display
  const formatDateForDisplay = (dateString) => {
    if (!dateString) return '';
    const date = new Date(dateString);
    if (isNaN(date.getTime())) return '';
    const day = date.getDate().toString().padStart(2, '0');
    const month = (date.getMonth() + 1).toString().padStart(2, '0');
    const year = date.getFullYear();
    return `${day}/${month}/${year}`;
  };

  // Convert DD/MM/YYYY to YYYY-MM-DD
  const parseDisplayDate = (displayDate) => {
    if (!displayDate) return '';
    const parts = displayDate.split('/');
    if (parts.length === 3) {
      const day = parts[0].padStart(2, '0');
      const month = parts[1].padStart(2, '0');
      const year = parts[2];
      if (year.length === 4 && !isNaN(parseInt(day)) && !isNaN(parseInt(month))) {
        return `${year}-${month}-${day}`;
      }
    }
    return '';
  };

  // Validate date format DD/MM/YYYY
  const isValidDisplayFormat = (displayDate) => {
    const regex = /^\d{1,2}\/\d{1,2}\/\d{4}$/;
    if (!regex.test(displayDate)) return false;
    const parts = displayDate.split('/');
    const day = parseInt(parts[0]);
    const month = parseInt(parts[1]);
    const year = parseInt(parts[2]);
    const date = new Date(year, month - 1, day);
    return date.getFullYear() === year &&
           date.getMonth() === month - 1 &&
           date.getDate() === day;
  };

  // Update local state when dateRange changes
  useEffect(() => {
    if (dateRange) {
      setStartDate(dateRange.start_date);
      setEndDate(dateRange.end_date);
      setDisplayStartDate(formatDateForDisplay(dateRange.start_date));
      setDisplayEndDate(formatDateForDisplay(dateRange.end_date));
    }
  }, [dateRange]);

  const handleDisplayChange = (type, value) => {
    // Only allow numbers and slashes
    const cleaned = value.replace(/[^\d/]/g, '');

    if (type === 'start') {
      setDisplayStartDate(cleaned);
      setValidationError('');
      // Try to parse if it looks complete
      if (isValidDisplayFormat(cleaned)) {
        const isoDate = parseDisplayDate(cleaned);
        setStartDate(isoDate);
      }
    } else {
      setDisplayEndDate(cleaned);
      setValidationError('');
      if (isValidDisplayFormat(cleaned)) {
        const isoDate = parseDisplayDate(cleaned);
        setEndDate(isoDate);
      }
    }
  };

  const handleNativeDateChange = (type, value) => {
    if (type === 'start') {
      setStartDate(value);
      setDisplayStartDate(formatDateForDisplay(value));
    } else {
      setEndDate(value);
      setDisplayEndDate(formatDateForDisplay(value));
    }
    setValidationError('');
  };

  const validateDateRange = () => {
    if (!startDate || !endDate) {
      setValidationError(t('dateRange.bothDatesRequired') || 'Both dates are required');
      return false;
    }

    const start = new Date(startDate);
    const end = new Date(endDate);

    if (isNaN(start.getTime()) || isNaN(end.getTime())) {
      setValidationError(t('dateRange.invalidDate') || 'Please enter valid dates');
      return false;
    }

    if (end < start) {
      setValidationError(t('dateRange.endBeforeStart') || 'End date cannot be before start date');
      return false;
    }

    return true;
  };

  const resetDatesFromRange = () => {
    if (!dateRange) return;
    setStartDate(dateRange.start_date);
    setEndDate(dateRange.end_date);
    setDisplayStartDate(formatDateForDisplay(dateRange.start_date));
    setDisplayEndDate(formatDateForDisplay(dateRange.end_date));
  };

  const beginInlineEdit = (field) => {
    resetDatesFromRange();
    setValidationError('');
    setEditingField(field);
  };

  const cancelInlineEdit = () => {
    resetDatesFromRange();
    setValidationError('');
    setEditingField(null);
  };

  const validateInlineField = (field) => {
    const displayValue = field === 'start' ? displayStartDate : displayEndDate;
    if (!isValidDisplayFormat(displayValue)) {
      setValidationError(t('dateRange.invalidDate') || 'Please enter valid dates');
      return false;
    }
    return validateDateRange();
  };

  const applyInlineEdit = (field) => {
    if (!validateInlineField(field)) return;
    setCustomRange({ start_date: startDate, end_date: endDate });
    setPeriod('custom');
    setEditingField(null);
    setValidationError('');
  };

  const handleInlineKeyPress = (e, field) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      applyInlineEdit(field);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      cancelInlineEdit();
    }
  };

  const periods = [
    { value: 'today', label: t('dateRange.today') || 'Today' },
    { value: 'yesterday', label: t('dateRange.yesterday') || 'Yesterday' },
    { value: 'week', label: t('dateRange.week') || 'Week' },
    { value: 'month', label: t('dateRange.month') || 'Month' },
    { value: 'year', label: t('dateRange.year') || 'Year' }
  ];

  const handleExploreClick = () => {
    if (dateRange) {
      navigate(`/explore/temporal/${dateRange.start_date}/${dateRange.end_date}`);
    }
  };

  return (
    <div className={`date-range-selector ${className}`}>
      {anchorDate && (showingPreviousDay || anchorHasData === false) && (
        <div className="date-range-anchor-note" role="status">
          {showingPreviousDay
            ? t('dateRange.showingPreviousDay', { date: formatDateForDisplay(anchorDate) })
            : t('dateRange.noDataYet', { date: formatDateForDisplay(anchorDate) })}
        </div>
      )}
      <div className="date-range-toolbar">
        <div className={`period-buttons-wrap ${periodScroll.left || periodScroll.right ? 'period-buttons-wrap--scrollable' : ''}`}>
          {periodScroll.left && (
            <button
              type="button"
              className="period-scroll-button period-scroll-button--left"
              onClick={() => scrollPeriods(-1)}
              aria-label={t('dateRange.scrollLeft') || 'Scroll periods left'}
              title={t('dateRange.scrollLeft') || 'Scroll periods left'}
            >
              <ChevronLeft size={16} />
            </button>
          )}
          <div
            className="period-buttons"
            ref={periodButtonsRef}
            onPointerDown={handlePeriodPointerDown}
            onPointerMove={handlePeriodPointerMove}
            onPointerUp={endPeriodDrag}
            onPointerCancel={endPeriodDrag}
            onPointerLeave={endPeriodDrag}
            onClickCapture={handlePeriodClickCapture}
          >
            {periods.map(({ value, label }) => (
              <button
                key={value}
                className={`period-button ${period === value ? 'active' : ''}`}
                onClick={() => {
                  setPeriod(value);
                  setEditingField(null);
                  setValidationError('');
                }}
              >
                {label}
              </button>
            ))}
          </div>
          {periodScroll.right && (
            <button
              type="button"
              className="period-scroll-button period-scroll-button--right"
              onClick={() => scrollPeriods(1)}
              aria-label={t('dateRange.scrollRight') || 'Scroll periods right'}
              title={t('dateRange.scrollRight') || 'Scroll periods right'}
            >
              <ChevronRight size={16} />
            </button>
          )}
        </div>
        {dateRange && (
          <div className="date-range-display-container">
            <div className={`date-range-display date-range-display-chip ${period === 'custom' ? 'custom-range' : ''}`}>
              <CalendarIcon size={16} className="date-range-icon" aria-hidden="true" />
              <span className="date-range-text">
                {editingField === 'start' && (
                  <span className="date-inline-editor">
                    <input
                      type="text"
                      value={displayStartDate}
                      onChange={(e) => handleDisplayChange('start', e.target.value)}
                      onKeyDown={(e) => handleInlineKeyPress(e, 'start')}
                      className={`date-inline-input ${validationError ? 'error' : ''}`}
                      placeholder="DD/MM/YYYY"
                      maxLength={10}
                      autoFocus
                      aria-label={t('dateRange.startDate') || 'Start date'}
                    />
                    <input
                      ref={startInputRef}
                      type="date"
                      value={startDate}
                      onChange={(e) => handleNativeDateChange('start', e.target.value)}
                      className="date-picker-hidden"
                      tabIndex={-1}
                    />
                    <button
                      className="date-inline-icon-button"
                      onClick={() => startInputRef.current?.showPicker?.() || startInputRef.current?.click()}
                      title={t('dateRange.openCalendar') || 'Open calendar'}
                      type="button"
                    >
                      <CalendarIcon size={14} />
                    </button>
                    <button
                      className="date-inline-icon-button date-inline-icon-button--apply"
                      onClick={() => applyInlineEdit('start')}
                      title={t('dateRange.apply') || 'Apply'}
                      type="button"
                    >
                      <CheckIcon size={14} />
                    </button>
                    <button
                      className="date-inline-icon-button"
                      onClick={cancelInlineEdit}
                      title={t('dateRange.cancel') || 'Cancel'}
                      type="button"
                    >
                      <XIcon size={14} />
                    </button>
                  </span>
                )}
                {editingField === 'end' && (
                  <span className="date-inline-editor date-inline-editor--end">
                    <input
                      type="text"
                      value={displayEndDate}
                      onChange={(e) => handleDisplayChange('end', e.target.value)}
                      onKeyDown={(e) => handleInlineKeyPress(e, 'end')}
                      className={`date-inline-input ${validationError ? 'error' : ''}`}
                      placeholder="DD/MM/YYYY"
                      maxLength={10}
                      autoFocus
                      aria-label={t('dateRange.endDate') || 'End date'}
                    />
                    <input
                      ref={endInputRef}
                      type="date"
                      value={endDate}
                      onChange={(e) => handleNativeDateChange('end', e.target.value)}
                      className="date-picker-hidden"
                      tabIndex={-1}
                    />
                    <button
                      className="date-inline-icon-button"
                      onClick={() => endInputRef.current?.showPicker?.() || endInputRef.current?.click()}
                      title={t('dateRange.openCalendar') || 'Open calendar'}
                      type="button"
                    >
                      <CalendarIcon size={14} />
                    </button>
                    <button
                      className="date-inline-icon-button date-inline-icon-button--apply"
                      onClick={() => applyInlineEdit('end')}
                      title={t('dateRange.apply') || 'Apply'}
                      type="button"
                    >
                      <CheckIcon size={14} />
                    </button>
                    <button
                      className="date-inline-icon-button"
                      onClick={cancelInlineEdit}
                      title={t('dateRange.cancel') || 'Cancel'}
                      type="button"
                    >
                      <XIcon size={14} />
                    </button>
                  </span>
                )}
                {!editingField && (
                  <>
                    <button
                      type="button"
                      className="date-range-date-button"
                      onClick={() => beginInlineEdit('start')}
                      title={t('dateRange.clickToEdit') || 'Click to edit'}
                    >
                      {formatDateForDisplay(dateRange.start_date)}
                    </button>
                    <span className="date-range-separator" aria-hidden="true">→</span>
                    <button
                      type="button"
                      className="date-range-date-button"
                      onClick={() => beginInlineEdit('end')}
                      title={t('dateRange.clickToEdit') || 'Click to edit'}
                    >
                      {formatDateForDisplay(dateRange.end_date)}
                    </button>
                  </>
                )}
              </span>
              <PencilIcon size={14} className="edit-hint" aria-hidden="true" />
            </div>
            {editingField && validationError && (
              <div className="validation-error">
                <AlertIcon size={14} className="validation-error-icon" />
                {validationError}
              </div>
            )}
          </div>
        )}
        <button
          className="explore-button"
          data-tour="home-explore"
          onClick={handleExploreClick}
          disabled={!dateRange}
          title={t('dateRange.exploreInDetail') || 'Explore this period in detail'}
        >
          <SearchIcon size={16} />
          <span>{t('dateRange.explore') || 'Explore'}</span>
        </button>
      </div>
    </div>
  );
};

export default DateRangeSelector;
