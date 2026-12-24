import { speak } from '../lib/speech.js';

const pretty = (s) => String(s || '').replace(/_/g, ' ');

export default function FeedbackCard({ data }) {
  const noIssue = !data?.issues || /^none\.?$/i.test(data.issues.trim());
  return (
    <section className="card" aria-labelledby="fbTitle">
      <h2 id="fbTitle">2. Your tutor says</h2>
      {!data ? (
        <div className="placeholder">Your feedback will show up here.</div>
      ) : (
        <>
          <div className="tags">
            {data.subject && <span className="tag">{pretty(data.subject)}</span>}
            <span className="tag">{data.detected_from === 'voice_audio' ? '🎤 from your voice' : '📷 from your paper'}</span>
          </div>
          <p className="say">{data.spoken_feedback}</p>
          <div className="row one">
            <button className="secondary" onClick={() => speak(data.spoken_feedback)}>🔊 Replay Voice</button>
          </div>
          <div className="box found"><h3>What I found</h3><p>{data.extracted_summary}</p></div>
          <div className="box well"><h3>✅ What you did well</h3><p>{data.strengths}</p></div>
          {!noIssue && <div className="box fix"><h3>🛠 What to fix</h3><p>{data.issues}</p></div>}
        </>
      )}
    </section>
  );
}
