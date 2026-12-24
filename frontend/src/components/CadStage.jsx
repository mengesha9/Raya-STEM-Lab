import { useEffect, useRef, useState } from 'react';
import StlViewer, { PIECE_COLORS } from './StlViewer.jsx';
import { compileScad, getParts } from '../lib/api.js';

const pretty = (name) => name.replace(/_/g, ' ');

function download(url, filename) {
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
}

export default function CadStage({ initialCode, initialStlUrl, initialPieces, initialZipUrl, initialWarnings, initialError }) {
  const [code, setCode] = useState(initialCode);
  // What was built last: one model, or the named pieces of an assembly.
  const [built, setBuilt] = useState({ stlUrl: initialStlUrl, pieces: initialPieces || [], zipUrl: initialZipUrl || null });
  const [hidden, setHidden] = useState([]);
  const [warnings, setWarnings] = useState(initialWarnings || []);
  const [building, setBuilding] = useState(false);
  const [msg, setMsg] = useState(
    initialError ? { text: 'I could not build this model yet:\n' + initialError, bad: true } : null
  );

  const [library, setLibrary] = useState([]);
  useEffect(() => {
    let live = true;
    getParts().then((list) => { if (live) setLibrary(list); }).catch(() => {});
    return () => { live = false; };
  }, []);

  async function build(andDownload) {
    setBuilding(true);
    setMsg({ text: 'Building…', bad: false });
    const result = await compileScad(code).catch((e) => ({ ok: false, error: e.message }));
    setBuilding(false);
    if (!result.ok) {
      setWarnings([]);
      setMsg({ text: 'OpenSCAD says:\n' + result.error, bad: true });
      return;
    }
    const pieces = result.pieces || [];
    setBuilt({ stlUrl: result.stl_url, pieces, zipUrl: result.zip_url || null });
    setHidden([]);
    setWarnings(result.warnings || []);
    if (andDownload && result.zip_url) {
      download(result.zip_url, 'my-parts.zip');
      setMsg({ text: `✅ Built! A zip with ${pieces.length} print files is downloading.`, bad: false });
    } else if (andDownload) {
      download(result.stl_url, 'my-model.stl');
      setMsg({ text: '✅ Built! Your .stl file is downloading.', bad: false });
    } else {
      setMsg(null);
    }
  }

  // Code that arrived without a compiled model (the demo) gets built once on arrival.
  const autoBuilt = useRef(false);
  useEffect(() => {
    if (autoBuilt.current || initialStlUrl || initialError || !initialCode) return;
    autoBuilt.current = true;
    build(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const isAssembly = built.pieces.length > 1;
  const models = isAssembly
    ? built.pieces.map((p, i) => ({ name: p.name, url: p.stl_url, color: PIECE_COLORS[i % PIECE_COLORS.length] }))
    : built.stlUrl ? [{ name: 'model', url: built.stlUrl, color: PIECE_COLORS[0] }] : [];
  const toggle = (name) => setHidden((h) => (h.includes(name) ? h.filter((n) => n !== name) : [...h, name]));

  return (
    <div className="cadGrid">
      <div>
        <StlViewer models={models} hidden={hidden} />
        <p className="hint">Drag to spin. Scroll to zoom.</p>
        {isAssembly && (
          <div className="pieces">
            <h3>{built.pieces.length} pieces. Tap a name to hide or show it.</h3>
            <ul>
              {built.pieces.map((p, i) => (
                <li key={p.name}>
                  <button
                    className={'pieceChip' + (hidden.includes(p.name) ? ' off' : '')}
                    aria-pressed={!hidden.includes(p.name)}
                    onClick={() => toggle(p.name)}
                  >
                    <span className="dot" style={{ background: PIECE_COLORS[i % PIECE_COLORS.length] }} />
                    {pretty(p.name)}
                  </button>
                  <a className="pieceLink" href={p.print_url} download={`${p.name}.stl`}>⬇ .stl</a>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <div>
        <label htmlFor="scad" className="codeLabel">OpenSCAD code (millimeters). Change a number and rebuild!</label>
        <textarea id="scad" spellCheck={false} value={code} onChange={(e) => setCode(e.target.value)} />
        <div className="row one">
          <button onClick={() => build(true)} disabled={building || !code.trim()}>🔧 Recompile &amp; Download {isAssembly ? 'all parts' : '.STL'}</button>
        </div>
        {msg && <div className={'cadMsg ' + (msg.bad ? 'bad' : 'good')}>{msg.text}</div>}
        {warnings.length > 0 && (
          <div className="box fix cadWarn">
            <h3>⚠ Some pieces do not fit together yet</h3>
            <ul>{warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            <p>Change the <code>at</code> numbers so the pieces just touch, then rebuild.</p>
          </div>
        )}
        {library.length > 0 && (
          <details className="partsHelp">
            <summary>🧩 Ready-made parts you can use</summary>
            <p>Type one of these in the code, change the numbers, and rebuild.</p>
            <ul>
              {library.map((p) => (
                <li key={p.name}>
                  <code>{p.signature}{p.kind === 'module' ? ';' : ''}</code>
                  <span>{p.description}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </div>
  );
}
