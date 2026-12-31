import React, { useState } from 'react';
import GuideBinder from '../components/GuideBinder';
import './GuideBinderPreviewPage.css';

const GuideBinderPreviewPage = () => {
  const [runId, setRunId] = useState(0);
  const [delay, setDelay] = useState(4000);

  return (
    <div className="guide-binder-preview">
      <h1>Guide binder</h1>
      <p>
        Paperclip guide assistant. The first mount starts large with a speech bubble,
        then docks to the lower-right corner. Clicking starts the home tour.
      </p>

      <div className="guide-binder-preview__controls">
        <button type="button" onClick={() => setRunId((id) => id + 1)}>
          Replay intro
        </button>
        <label>
          Dock delay (ms)
          <input
            type="number"
            min="500"
            step="500"
            value={delay}
            onChange={(event) => setDelay(Number(event.target.value) || 4000)}
          />
        </label>
      </div>

      <GuideBinder key={runId} autoDockDelay={delay} forceHero tourId="home" />
    </div>
  );
};

export default GuideBinderPreviewPage;
