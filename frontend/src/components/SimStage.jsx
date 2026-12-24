import { useEffect, useRef, useState } from 'react';
import { runSimulation, verdictText, SIM_WIDTH, SIM_HEIGHT, YOU_COLOR, TRUE_COLOR } from '../lib/simulations.js';

export default function SimStage({ params }) {
  const canvasRef = useRef(null);
  const [replay, setReplay] = useState(0);

  useEffect(() => runSimulation(canvasRef.current, params), [params, replay]);

  return (
    <div>
      <canvas ref={canvasRef} className="simCanvas" width={SIM_WIDTH} height={SIM_HEIGHT} />
      <div className="verdict">{verdictText(params)}</div>
      <div className="legend">
        <span><span className="dot" style={{ background: YOU_COLOR }} />Your answer</span>
        <span><span className="dot" style={{ background: TRUE_COLOR }} />True physics</span>
      </div>
      <div className="row one">
        <button onClick={() => setReplay((n) => n + 1)}>▶ Replay Simulation</button>
      </div>
    </div>
  );
}
