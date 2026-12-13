import {useEffect, useId, useRef, useState} from 'react';
import {Camera, ImagePlus, X} from 'lucide-react';
<<<<<<< HEAD
import {cameraFilter, captureFrame, requiredAgreement, useLiveIdentification} from './liveIdentification';
import ClassificationBuffer from './ClassificationBuffer';
=======
import {api} from './api';
import {captureFrame, liveGeminiSupported, requiredAgreement, useLiveIdentification} from './liveIdentification';
>>>>>>> JiantestingUI

function cameraError(error: unknown) {
  const name = error instanceof Error || error instanceof DOMException ? error.name : '';
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'Camera access was blocked. Allow it in your browser settings or open Shellfie in a browser tab.';
  }
  if (name === 'NotFoundError') return 'No camera was found. Connect a camera or upload a photo.';
  if (name === 'NotReadableError') return 'The camera may be busy. Close any other app using it and try again.';
  return 'The camera could not start. Try again or upload a photo.';
}

export default function CameraCapture({onClose, onPhoto, onUpload, onUsePhotoMode, live = false}: {
  onClose: () => void; onPhoto: (photo: File) => void; onUpload: () => void; live?: boolean;
  onUsePhotoMode: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const preview = useRef<HTMLVideoElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const headingId = useId();
  const [ready, setReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [cameraId, setCameraId] = useState('');
  const [nextCameraId, setNextCameraId] = useState('');
  const [offerPhoto, setOfferPhoto] = useState(false);
  const [lastSpecies, setLastSpecies] = useState<[string, string][]>([]);
  const [overlay, setOverlay] = useState({width: 0, height: 0});
  const [geminiAvailable, setGeminiAvailable] = useState(false);
  const [geminiOptIn, setGeminiOptIn] = useState(false);
  const {tracks, message} = useLiveIdentification(preview, live && ready && !error, geminiAvailable && geminiOptIn);

  useEffect(() => {
    if (!live || !liveGeminiSupported) return;
    const controller = new AbortController();
    void api<{live_gemini_available: boolean}>('/model', {signal: controller.signal})
      .then(model => {
        if (!controller.signal.aborted) setGeminiAvailable(model.live_gemini_available === true);
      }).catch(() => {});
    return () => controller.abort();
  }, [live]);

  useEffect(() => {
    const confirmed = new Map<string, string>();
    for (const track of tracks) {
      if (track.source !== 'gemini_assisted' && track.agreement >= requiredAgreement && track.species_id && track.name) {
        confirmed.set(track.species_id, track.name);
      }
    }
    if (confirmed.size) setLastSpecies([...confirmed]);
  }, [tracks]);

  useEffect(() => {
    if (!live || !ready || error || lastSpecies.length) return;
    const timer = window.setTimeout(() => setOfferPhoto(true), 7000);
    return () => window.clearTimeout(timer);
  }, [live, ready, error, lastSpecies.length]);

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
          video: {...(cameraId ? {deviceId: {exact: cameraId}} : {facingMode: {ideal: 'environment'}}),
            width: {ideal: 1600}, height: {ideal: 1200}},
        });
        if (!active) {
          stream.getTracks().forEach(track => track.stop());
          return;
        }
        video.srcObject = stream;
        const currentId = stream.getVideoTracks()[0]?.getSettings?.().deviceId ?? cameraId;
        const devices = await navigator.mediaDevices.enumerateDevices?.().catch(() => []);
        if (!active) return;
        const cameras = devices?.filter(device => device.kind === 'videoinput' && device.deviceId) ?? [];
        const currentIndex = cameras.findIndex(device => device.deviceId === currentId);
        if (cameras.length > 1 && currentIndex >= 0) {
          setNextCameraId(cameras[(currentIndex + 1) % cameras.length].deviceId);
        }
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
  }, [cameraId]);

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
        style={{filter: cameraFilter}}
        onLoadedData={() => setReady(true)} onPlaying={() => setReady(true)}/>
      {live && ready && <div className="live-camera-overlay" style={overlay} aria-hidden="true">
<<<<<<< HEAD
        {tracks.map(({id, displayBounds: [left, top, right, bottom], name, agreement, decision, tentative}) =>
=======
        {tracks.map(({id, displayBounds: [left, top, right, bottom], name, agreement, decision, source, reason}) =>
>>>>>>> JiantestingUI
          <div className="live-camera-box" key={id}
            data-confirmed={agreement >= requiredAgreement}
            data-tag-inside={top < .09}
            data-tag-right={left > .55}
            style={{left: `${left * 100}%`, top: `${top * 100}%`,
              width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%`}}>
<<<<<<< HEAD
            <span>{agreement >= requiredAgreement && name ? name : tentative ? 'Possible crab' : decision === 'unsure' ? 'Unsure' : 'CRAB'}</span>
=======
            <span>{agreement >= requiredAgreement && name
              ? source === 'gemini_assisted' ? `${name} (Gemini-assisted)` : name
              : reason === 'gemini_checking' ? 'Checking species' : decision === 'unsure' ? 'Unsure' : 'CRAB'}</span>
>>>>>>> JiantestingUI
          </div>)}
      </div>}
      {!ready && !error && <p role="status">Allow camera access to see the live preview.</p>}
      {!ready && error && <Camera size={32} aria-hidden="true"/>}
    </div>
    {error ? <p className="camera-message" role="alert">{error}</p>
      : live ? <p className="camera-message" role="status">{ready ? message : 'Live frames are checked without saving an observation.'}</p>
      : <p className="camera-message">Keep the whole crab in view.</p>}
<<<<<<< HEAD
    {live && ready && !error && <ClassificationBuffer tracks={tracks}/>}
=======
    {live && geminiAvailable && !error && <label className="camera-gemini">
      <input type="checkbox" checked={geminiOptIn} onChange={event => setGeminiOptIn(event.target.checked)}/>
      <span>Gemini second opinion <small>Sends selected uncertain crab crops to Google.</small></span>
    </label>}
>>>>>>> JiantestingUI
    {live && lastSpecies.length > 0 && <p className="camera-message">Last identified</p>}
    {(!live || error || lastSpecies.length > 0 || (ready && (nextCameraId || offerPhoto))) && <div className="camera-actions">
      {live && lastSpecies.map(([speciesId, name]) =>
        <a className="primary" key={speciesId} href={`#/field-guide/${encodeURIComponent(speciesId)}`} onClick={close}>
          View {name} profile
        </a>)}
      {live && ready && nextCameraId && <button type="button" className="secondary" onClick={() => {
        setReady(false);
        setOfferPhoto(false);
        setCameraId(nextCameraId);
        setNextCameraId('');
      }}>Switch camera</button>}
      {live && ready && !error && offerPhoto && !lastSpecies.length &&
        <button type="button" className="secondary" onClick={onUsePhotoMode}>Take a photo</button>}
      {!live && <button type="button" className="primary" onClick={takePhoto} disabled={!ready || saving}>
        <Camera size={18} aria-hidden="true"/> {saving ? 'Saving photo…' : 'Capture photo'}
      </button>}
      {error && <button type="button" className="secondary" onClick={() => {close(); onUpload();}}>
        <ImagePlus size={18} aria-hidden="true"/> Upload instead
      </button>}
    </div>}
  </dialog>;
}
