import { useCallback, useEffect, useState } from 'react';
import InputPanel from './components/InputPanel.jsx';
import FeedbackCard from './components/FeedbackCard.jsx';
import Stage from './components/Stage.jsx';
import { analyzeFile, getHealth } from './lib/api.js';
import { DEMOS } from './lib/demos.js';
import { speak, stopSpeaking } from './lib/speech.js';

function useHealth() {
  const [status, setStatus] = useState({ text: 'Checking…', bad: false });
  useEffect(() => {
    getHealth()
      .then((h) => {
        const problems = [];
        if (!h.ai_configured) problems.push('no AI key');
        if (!h.openscad_bin) problems.push('OpenSCAD not found');
        setStatus(problems.length ? { text: '⚠ ' + problems.join(' · '), bad: true } : { text: '● Ready', bad: false });
      })
      .catch(() => setStatus({ text: '⚠ server offline', bad: true }));
  }, []);
  return status;
}

export default function App() {
  const status = useHealth();
  // `id` changes with every new answer so the stage and the voice restart.
  const [answer, setAnswer] = useState(null); // { id, data }
  const [busy, setBusy] = useState(null); // null | message
  const [error, setError] = useState('');

  const show = useCallback((data) => {
    setAnswer((prev) => ({ id: (prev?.id ?? 0) + 1, data }));
  }, []);

  useEffect(() => {
    if (answer) speak(answer.data.spoken_feedback);
  }, [answer]);

  const analyze = useCallback(async (blob, filename) => {
    setError('');
    stopSpeaking();
    setBusy(blob.type.startsWith('audio') ? '👂 Listening to your idea…' : '🔎 Looking at your work…');
    try {
      show(await analyzeFile(blob, filename));
    } catch (e) {
      setError(e.message || 'Something went wrong. Please try again.');
    } finally {
      setBusy(null);
    }
  }, [show]);

  const runDemo = useCallback((name) => {
    if (!DEMOS[name]) return;
    setError('');
    show(structuredClone(DEMOS[name]));
  }, [show]);

  // http://localhost:8000/?demo=projectile opens straight into a demo.
  useEffect(() => {
    const name = new URLSearchParams(window.location.search).get('demo');
    if (name) runDemo(name);
  }, [runDemo]);

  return (
    <>
      <header>
        <h1>Raya <span>STEM</span> Lab</h1>
        <p>Show your paper or tell me your idea. I will bring it to life!</p>
        <div className={'status' + (status.bad ? ' bad' : '')}>{status.text}</div>
      </header>
      <main>
        <div className="col">
          <InputPanel busy={busy} error={error} onError={setError} onSubmit={analyze} onDemo={runDemo} />
          <FeedbackCard data={answer?.data} />
        </div>
        <Stage key={answer?.id ?? 0} data={answer?.data} />
      </main>
    </>
  );
}
