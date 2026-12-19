import React, { useEffect, useId, useState } from 'react';
import { useTranslation } from '../contexts/TranslationContext';
import './DataDrillLoader.css';

const LAND_BIT_PATH = 'M68 50 H92 L86 78 Q80 84 74 78 Z';
const LAND_FLUTE_OFFSETS = [34, 48, 62, 76, 90, 104];

const OFFSHORE_BIT_PATH = 'M105 66 H123 L118 86 Q114 92 110 86 Z';
const OFFSHORE_FLUTE_OFFSETS = [50, 64, 78, 92, 106, 120];

const LandDrillArt = ({ clipId }) => (
  <svg
    className="data-drill-loader__art data-drill-loader__art--land"
    viewBox="0 0 160 100"
    width="128"
    height="80"
    aria-hidden="true"
    focusable="false"
  >
    <defs>
      <clipPath id={clipId}>
        <path d={LAND_BIT_PATH} />
      </clipPath>
    </defs>

    <g className="dd-ground">
      <rect x="8" y="66" width="144" height="12" rx="6" fill="var(--palette-bg-subtle)" />
      <rect x="20" y="76" width="132" height="12" rx="6" fill="var(--palette-primary)" opacity="0.28" />
      <rect x="34" y="86" width="108" height="8" rx="4" fill="var(--palette-primary)" opacity="0.18" />
      <rect x="22" y="70" width="16" height="3" rx="1.5" fill="var(--muted-text)" opacity="0.55" />
      <rect x="114" y="70" width="20" height="3" rx="1.5" fill="var(--muted-text)" opacity="0.55" />
      <rect x="42" y="80" width="18" height="3" rx="1.5" fill="var(--card-bg)" opacity="0.7" />
      <rect x="100" y="80" width="14" height="3" rx="1.5" fill="var(--card-bg)" opacity="0.7" />
      <ellipse cx="80" cy="66" rx="17" ry="4" fill="var(--bg-color)" />
    </g>

    <g className="dd-chips">
      <circle className="dd-chip dd-chip--1" cx="61" cy="63" r="2.4" fill="var(--palette-primary)" />
      <circle className="dd-chip dd-chip--2" cx="99" cy="62" r="2.1" fill="var(--palette-secondary)" />
      <circle className="dd-chip dd-chip--3" cx="53" cy="57" r="1.7" fill="var(--muted-text)" />
    </g>

    <g className="dd-rig">
      <rect x="50" y="8" width="60" height="8" rx="4" fill="var(--palette-secondary)" />
      <rect x="58" y="16" width="44" height="26" rx="7" fill="var(--palette-primary)" />
      <rect x="65" y="24" width="30" height="4" rx="2" fill="var(--palette-bg-subtle)" opacity="0.85" />
      <rect x="73" y="42" width="14" height="8" rx="2" fill="var(--palette-secondary)" />
      <path d={LAND_BIT_PATH} fill="var(--card-bg)" />
      <g clipPath={`url(#${clipId})`} fill="var(--palette-primary)" opacity="0.9">
        <g className="dd-flutes">
          {LAND_FLUTE_OFFSETS.map((offset) => (
            <path
              key={offset}
              d={`M60 ${offset} L100 ${offset + 10} L100 ${offset + 14} L60 ${offset + 4} Z`}
            />
          ))}
        </g>
      </g>
      <path d={LAND_BIT_PATH} fill="none" stroke="var(--palette-secondary)" strokeWidth="2.4" strokeLinejoin="round" />
    </g>
  </svg>
);

const OffshoreDrillArt = ({ clipId }) => (
  <svg
    className="data-drill-loader__art data-drill-loader__art--offshore"
    viewBox="0 0 180 110"
    width="144"
    height="88"
    aria-hidden="true"
    focusable="false"
  >
    <defs>
      <clipPath id={clipId}>
        <path d={OFFSHORE_BIT_PATH} />
      </clipPath>
    </defs>

    <path
      className="dd-water"
      d="M4 60 Q14 55 24 60 T44 60 T64 60 T84 60 T104 60 T124 60 T144 60 T164 60 T184 60 L184 80 L4 80 Z"
      fill="var(--palette-primary)"
      opacity="0.16"
    />

    <g className="dd-ground">
      <rect x="6" y="78" width="168" height="12" rx="6" fill="var(--palette-bg-subtle)" />
      <rect x="18" y="88" width="144" height="12" rx="6" fill="var(--palette-primary)" opacity="0.28" />
      <rect x="32" y="98" width="116" height="8" rx="4" fill="var(--palette-primary)" opacity="0.18" />
      <rect x="20" y="82" width="18" height="3" rx="1.5" fill="var(--muted-text)" opacity="0.55" />
      <rect x="128" y="82" width="22" height="3" rx="1.5" fill="var(--muted-text)" opacity="0.55" />
      <rect x="44" y="92" width="18" height="3" rx="1.5" fill="var(--card-bg)" opacity="0.7" />
      <rect x="110" y="92" width="14" height="3" rx="1.5" fill="var(--card-bg)" opacity="0.7" />
      <ellipse cx="114" cy="78" rx="17" ry="4" fill="var(--bg-color)" />
    </g>

    <g className="dd-wave dd-wave--a" fill="none" stroke="var(--palette-primary)" strokeWidth="2" strokeLinecap="round" opacity="0.5">
      <path d="M-24 61 Q-14 56 -4 61 T16 61 T36 61 T56 61 T76 61 T96 61 T116 61 T136 61 T156 61 T176 61 T196 61" />
    </g>
    <g className="dd-wave dd-wave--b" fill="none" stroke="var(--palette-primary)" strokeWidth="1.5" strokeLinecap="round" opacity="0.3">
      <path d="M-16 66 Q-6 62 4 66 T24 66 T44 66 T64 66 T84 66 T104 66 T124 66 T144 66 T164 66 T184 66" />
    </g>

    <g className="dd-rig">
      <path d="M44 48 H136 L131 62 H49 Z" fill="var(--palette-secondary)" />
      <rect x="44" y="45" width="92" height="6" rx="3" fill="var(--palette-primary)" />

      <rect x="52" y="35" width="20" height="10" rx="2" fill="var(--card-bg)" stroke="var(--palette-secondary)" strokeWidth="1.8" />
      <rect x="56" y="38" width="6" height="3" rx="1" fill="var(--palette-primary)" />

      <rect x="88" y="12" width="6" height="34" rx="3" fill="var(--palette-primary)" />
      <rect x="84" y="20" width="14" height="3" rx="1.5" fill="var(--palette-secondary)" />
      <rect x="85" y="32" width="12" height="2.5" rx="1.25" fill="var(--palette-secondary)" opacity="0.8" />
      <line x1="91" y1="14" x2="116" y2="24" stroke="var(--palette-primary)" strokeWidth="5" strokeLinecap="round" />
      <circle cx="116" cy="24" r="3" fill="var(--palette-secondary)" />
      <line x1="116" y1="27" x2="114" y2="36" stroke="var(--palette-secondary)" strokeWidth="1.6" />
      <rect x="107" y="35" width="14" height="7" rx="2" fill="var(--palette-secondary)" />
      <rect x="111" y="42" width="6" height="28" fill="var(--palette-primary)" />

      <path d={OFFSHORE_BIT_PATH} fill="var(--card-bg)" />
      <g clipPath={`url(#${clipId})`} fill="var(--palette-primary)" opacity="0.9">
        <g className="dd-flutes">
          {OFFSHORE_FLUTE_OFFSETS.map((offset) => (
            <path
              key={offset}
              d={`M100 ${offset} L128 ${offset + 10} L128 ${offset + 14} L100 ${offset + 4} Z`}
            />
          ))}
        </g>
      </g>
      <path d={OFFSHORE_BIT_PATH} fill="none" stroke="var(--palette-secondary)" strokeWidth="2.4" strokeLinejoin="round" />
    </g>

    <g className="dd-chips">
      <circle className="dd-chip dd-chip--1" cx="98" cy="74" r="2.4" fill="var(--palette-primary)" />
      <circle className="dd-chip dd-chip--2" cx="131" cy="73" r="2.1" fill="var(--palette-secondary)" />
      <circle className="dd-chip dd-chip--3" cx="90" cy="68" r="1.7" fill="var(--muted-text)" />
    </g>
  </svg>
);

const DataDrillLoader = ({ title, detail, variant = 'offshore' }) => {
  const { t } = useTranslation();
  const clipId = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const [motionPaused, setMotionPaused] = useState(false);
  const [showPauseControl, setShowPauseControl] = useState(false);
  const isLand = variant === 'land';

  useEffect(() => {
    const timer = setTimeout(() => setShowPauseControl(true), 5000);
    return () => clearTimeout(timer);
  }, []);

  return (
    <div className={`data-drill-loader${motionPaused ? ' is-paused' : ''}`}>
      <div className="data-drill-loader__inner" role="status" aria-live="polite">
        {isLand ? <LandDrillArt clipId={clipId} /> : <OffshoreDrillArt clipId={clipId} />}

        <p className="data-drill-loader__title">{title}</p>
        {detail ? <p className="data-drill-loader__detail">{detail}</p> : null}
      </div>

      {showPauseControl && (
        <button
          type="button"
          className="data-drill-loader__pause"
          onClick={() => setMotionPaused((paused) => !paused)}
        >
          {motionPaused ? t('common.resumeAnimation') : t('common.pauseAnimation')}
        </button>
      )}
    </div>
  );
};

export default DataDrillLoader;
