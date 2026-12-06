import {useEffect, useId, useRef, useState} from 'react';
import {Camera, ImagePlus, X} from 'lucide-react';
import {captureFrame, requiredAgreement, useLiveIdentification} from './liveIdentification';

function cameraError(error: unknown) {
  const name = error instanceof Error || error instanceof DOMException ? error.name : '';
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'Camera access was blocked. Allow it in your browser settings or open Shellfie in a browser tab.';
  }
  if (name === 'NotFoundError') return 'No camera was found. Connect a camera or upload a photo.';
  if (name === 'NotReadableError') return 'The camera may be busy. Close any other app using it and try again.';
  return 'The camera could not start. Try again or upload a photo.';
}

export default function CameraCapture({onClose, onPhoto, onUpload, live = false}: {
  onClose: () => void; onPhoto: (photo: File) => void; onUpload: () => void; live?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const preview = useRef<HTMLVideoElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const headingId = useId();
  const [ready, setReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [overlay, setOverlay] = useState({width: 0, height: 0});
  const {tracks, message} = useLiveIdentification(preview, live && ready && !error);
  const confirmedSpecies = new Map(tracks.filter(track => track.agreement >= requiredAgreement)
    .map(track => [track.species_id, track.name]));

  useEffect(() => {
    const video = preview.current;
    const container = frame.current;
    if (!live || !ready || !video || !container) return;
    const measure = () => {
      const {videoWidth: width, videoHeight: height} = video;
      if (!width || !height) return;
      const scale = Math.min(container.clientWidth / width, container.clientHeight / height);
      setOverlay({width: width * scale, height: height * scale});
    };
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    video.addEventListener('resize', measure);
    measure();
    return () => {
      observer.disconnect();
      video.removeEventListener('resize', measure);
    };
  }, [live, ready]);

  useEffect(() => {
    const modal = dialog.current;
    const video = preview.current;
    if (!modal || !video) return;
    if (!modal.open) modal.showModal();

    let active = true;
    let stream: MediaStream | undefined;
    async function startCamera() {
      if (!active || !video) return;
      if (!navigator.mediaDevices?.getUserMedia) {
        setError(window.isSecureContext === false
          ? 'Open Shellfie over HTTPS or on localhost to use the camera.'
          : 'This browser cannot open a live camera. You can upload a photo instead.');
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: {facingMode: {ideal: 'environment'}, width: {ideal: 1600}, height: {ideal: 1200}},
        });
        if (active) video.srcObject = stream;
        else stream.getTracks().forEach(track => track.stop());
      } catch (cause) {
        if (active) setError(cameraError(cause));
      }
    }

    // Let the effect's development cleanup run before requesting the camera.
    queueMicrotask(() => void startCamera());
    return () => {
      active = false;
      stream?.getTracks().forEach(track => track.stop());
      video.srcObject = null;
    };
  }, []);

  function close() {
    dialog.current?.close();
    onClose();
  }

  async function takePhoto() {
    const video = preview.current;
    if (!video || !video.videoWidth || !video.videoHeight || saving) return;
    setSaving(true);
    setError('');
    try {
      const blob = await captureFrame(video, 2048, .9);
      if (!dialog.current?.open) return;
      close();
      onPhoto(new File([blob], 'shellfie-camera.jpg', {type: 'image/jpeg'}));
    } catch {
      if (!dialog.current?.open) return;
      setError('Could not save this frame. Try taking the photo again.');
      setSaving(false);
    }
  }

  return <dialog ref={dialog} className="camera-capture" aria-labelledby={headingId} onCancel={event => {
    event.preventDefault();
    close();
  }}>
    <header className="camera-toolbar">
      <h2 id={headingId}>{live ? 'Live crab identification' : 'Take a crab photo'}</h2>
      <button type="button" autoFocus className="camera-close" aria-label="Close camera" onClick={close}><X size={20}/></button>
    </header>
    <div ref={frame} className="camera-frame" data-ready={ready}>
      <video ref={preview} autoPlay muted playsInline aria-label="Live camera preview"
        onLoadedData={() => setReady(true)} onPlaying={() => setReady(true)}/>
      {live && ready && <div className="live-camera-overlay" style={overlay} aria-hidden="true">
        {tracks.map(({id, bounds: [left, top, right, bottom], name, agreement}) =>
          <div className="live-camera-box" key={id}
            data-confirmed={agreement >= requiredAgreement}
            data-tag-inside={top < .09}
            data-tag-right={left > .55}
            style={{left: `${left * 100}%`, top: `${top * 100}%`,
              width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%`}}>
            <span>{agreement >= requiredAgreement && name ? name : 'CRAB'}</span>
          </div>)}
      </div>}
      {!ready && !error && <p role="status">Allow camera access to see the live preview.</p>}
      {!ready && error && <Camera size={32} aria-hidden="true"/>}
    </div>
    {error ? <p className="camera-message" role="alert">{error}</p>
      : live ? <p className="camera-message" role="status">{ready ? message : 'Live frames are checked without saving an observation.'}</p>
      : <p className="camera-message">Keep the whole crab in view.</p>}
    {(!live || error || confirmedSpecies.size > 0) && <div className="camera-actions">
      {live && ready && !error && [...confirmedSpecies].map(([speciesId, name]) => speciesId && name &&
        <a className="primary" key={speciesId} href={`#/field-guide/${encodeURIComponent(speciesId)}`} onClick={close}>
          View {name} profile
        </a>)}
      {!live && <button type="button" className="primary" onClick={takePhoto} disabled={!ready || saving}>
        <Camera size={18} aria-hidden="true"/> {saving ? 'Saving photo…' : 'Capture photo'}
      </button>}
      {error && <button type="button" className="secondary" onClick={() => {close(); onUpload();}}>
        <ImagePlus size={18} aria-hidden="true"/> Upload instead
      </button>}
    </div>}
  </dialog>;
}
