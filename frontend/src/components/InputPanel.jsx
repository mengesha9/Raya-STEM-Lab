import { useEffect, useRef, useState } from 'react';
import { toWav } from '../lib/audio.js';
import { stopSpeaking } from '../lib/speech.js';

const DEMO_BUTTONS = [
  ['force_motion', 'Cart'],
  ['projectile', 'Throw'],
  ['circuit', 'Circuit'],
  ['cad', '3D part'],
  ['gears', 'Gear pair'],
  ['clarify', 'Question'],
];

function cameraProblem(err) {
  switch (err?.name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return 'The camera is blocked. Click the camera or lock icon in the address bar and choose Allow. '
        + 'On a Mac, also check System Settings → Privacy & Security → Camera.';
    case 'NotFoundError':
    case 'OverconstrainedError':
      return 'No camera found. Plug one in, or upload a photo instead.';
    case 'NotReadableError':
      return 'Another app is using the camera. Close it and try again.';
    default:
      return 'The camera could not start. You can upload a photo instead.';
  }
}

/** Live webcam with device picker. Returns the <video> ref and camera state. */
function useCamera() {
  const videoRef = useRef(null);
  const [deviceId, setDeviceId] = useState('');
  const [cameras, setCameras] = useState([]);
  const [ready, setReady] = useState(false);
  const [message, setMessage] = useState('Starting camera…');
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setMessage('No camera here. You can upload a photo instead.');
      return undefined;
    }
    let cancelled = false;
    let stream = null;
    setReady(false);
    setFailed(false);
    setMessage('Starting camera…');
    navigator.mediaDevices
      .getUserMedia({
        video: deviceId ? { deviceId: { exact: deviceId } } : { width: { ideal: 1920 }, height: { ideal: 1080 } },
      })
      .then(async (s) => {
        if (cancelled) { s.getTracks().forEach((t) => t.stop()); return; }
        stream = s;
        if (videoRef.current) videoRef.current.srcObject = s;
        setReady(true);
        setMessage('');
        const all = await navigator.mediaDevices.enumerateDevices();
        if (cancelled) return;
        setCameras(all.filter((d) => d.kind === 'videoinput'));
        if (!deviceId) setDeviceId(s.getVideoTracks()[0]?.getSettings().deviceId || '');
      })
      .catch((err) => {
        if (cancelled) return;
        setMessage(cameraProblem(err));
        setFailed(true);
      });
    return () => {
      cancelled = true;
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [deviceId, attempt]);

  const retry = () => { setDeviceId(''); setAttempt((n) => n + 1); };
  return { videoRef, cameras, deviceId, setDeviceId, ready, message, failed, retry };
}

/** Push-to-talk recorder. Calls onClip(blob, filename) with a WAV when possible. */
function useRecorder({ onClip, onError }) {
  const rec = useRef(null); // { recorder, stream, chunks, startedAt }
  const wantStop = useRef(false);
  const [recording, setRecording] = useState(false);

  async function start() {
    if (rec.current) return;
    wantStop.current = false;
    onError('');
    stopSpeaking();
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      onError(err?.name === 'NotFoundError'
        ? 'No microphone found. Plug one in and try again.'
        : 'The microphone is blocked. Click the lock icon in the address bar and choose Allow. '
          + 'On a Mac, also check System Settings → Privacy & Security → Microphone.');
      return;
    }
    if (wantStop.current) {
      // The button was let go while the browser was asking for permission or opening the mic.
      stream.getTracks().forEach((t) => t.stop());
      onError('The microphone is ready. Now hold the yellow button down and speak.');
      return;
    }
    const recorder = new MediaRecorder(stream);
    const session = { recorder, stream, chunks: [], startedAt: Date.now() };
    rec.current = session;
    recorder.ondataavailable = (e) => { if (e.data.size) session.chunks.push(e.data); };
    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      rec.current = null;
      setRecording(false);
      if (Date.now() - session.startedAt < 700) {
        onError('That was too short. Keep the yellow button held down the whole time you speak, then let go.');
        return;
      }
      const raw = new Blob(session.chunks, { type: recorder.mimeType || 'audio/webm' });
      const wav = await toWav(raw).catch(() => null);
      onClip(wav || raw, wav ? 'voice.wav' : 'voice.webm');
    };
    recorder.start();
    setRecording(true);
  }

  function stop() {
    wantStop.current = true;
    const recorder = rec.current?.recorder;
    if (recorder && recorder.state === 'recording') recorder.stop();
  }

  useEffect(() => () => {
    rec.current?.stream.getTracks().forEach((t) => t.stop());
  }, []);

  return { recording, start, stop };
}

export default function InputPanel({ busy, error, onError, onSubmit, onDemo }) {
  const cam = useCamera();
  const mic = useRecorder({ onClip: onSubmit, onError });
  const [shotUrl, setShotUrl] = useState('');

  // Show the photo that was sent for a few seconds, then go back to the live camera.
  function flash(blob) {
    setShotUrl(URL.createObjectURL(blob));
  }
  useEffect(() => {
    if (!shotUrl) return undefined;
    const timer = setTimeout(() => setShotUrl(''), 4000);
    return () => { clearTimeout(timer); URL.revokeObjectURL(shotUrl); };
  }, [shotUrl]);

  function capture() {
    const video = cam.videoRef.current;
    if (!video?.videoWidth) return;
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d').drawImage(video, 0, 0);
    canvas.toBlob((blob) => {
      if (!blob) return;
      flash(blob);
      onSubmit(blob, 'paper.jpg');
    }, 'image/jpeg', 0.9);
  }

  function upload(e) {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    flash(file);
    onSubmit(file, file.name);
  }

  const isKey = (e) => e.key === ' ' || e.key === 'Enter';

  return (
    <section className="card" aria-labelledby="inTitle">
      <h2 id="inTitle">1. Show or tell</h2>

      <div className="camWrap">
        <video ref={cam.videoRef} autoPlay playsInline muted />
        {shotUrl && <img className="shot" src={shotUrl} alt="The photo you just sent" />}
        {cam.message && (
          <div className="camMsg">
            <div>
              <p>{cam.message}</p>
              {cam.failed && <button className="secondary" onClick={cam.retry}>Try camera again</button>}
            </div>
          </div>
        )}
      </div>
      {cam.cameras.length > 1 && (
        <select aria-label="Choose camera" value={cam.deviceId} onChange={(e) => cam.setDeviceId(e.target.value)}>
          {cam.cameras.map((c, i) => (
            <option key={c.deviceId} value={c.deviceId}>{c.label || `Camera ${i + 1}`}</option>
          ))}
        </select>
      )}

      <div className="row">
        <button onClick={capture} disabled={!!busy || !cam.ready}>📷 Capture Paper</button>
        <label className="filebtn">
          📁 Upload Photo
          <input type="file" accept="image/*" hidden onChange={upload} disabled={!!busy} />
        </label>
      </div>
      <div className="row one">
        <button
          className={'talk' + (mic.recording ? ' recording' : '')}
          disabled={!!busy}
          onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); mic.start(); }}
          onPointerUp={mic.stop}
          onPointerCancel={mic.stop}
          onKeyDown={(e) => { if (isKey(e) && !e.repeat) { e.preventDefault(); mic.start(); } }}
          onKeyUp={(e) => { if (isKey(e)) mic.stop(); }}
          onContextMenu={(e) => e.preventDefault()}
        >
          {mic.recording ? '🔴 Listening… let go when done' : '🎤 Hold to Speak'}
        </button>
      </div>

      {busy && <div className="busy" role="status">{busy}</div>}
      {error && <div className="error" role="alert">{error}</div>}

      <div className="demo">
        No paper yet? Try a demo:
        {DEMO_BUTTONS.map(([name, text]) => (
          <button key={name} className="secondary" onClick={() => onDemo(name)}>{text}</button>
        ))}
      </div>
    </section>
  );
}
