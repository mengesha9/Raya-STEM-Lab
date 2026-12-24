import SimStage from './SimStage.jsx';
import CadStage from './CadStage.jsx';

export default function Stage({ data }) {
  let body;
  if (!data) {
    body = (
      <div className="placeholder">
        Capture your paper or hold the yellow button and speak.<br />
        Your simulation or 3D model will appear here.
      </div>
    );
  } else if (data.mode === 'simulation' && data.simulation_params) {
    body = <SimStage params={data.simulation_params} />;
  } else if (data.mode === 'cad') {
    body = <CadStage initialCode={data.cad_code || ''} initialStlUrl={data.stl_url || null} initialPieces={data.pieces} initialZipUrl={data.zip_url} initialWarnings={data.cad_warnings} initialError={data.cad_error || ''} />;
  } else {
    body = (
      <div className="clarify">
        <div className="big">🤔</div>
        <div className="lead">I need a little more help:</div>
        <div className="q">{data.clarifying_question || data.spoken_feedback}</div>
        <div>Take a new photo, or hold the yellow button and tell me.</div>
      </div>
    );
  }
  return (
    <section className="card" aria-labelledby="stTitle">
      <h2 id="stTitle">3. See it come alive</h2>
      {body}
    </section>
  );
}
