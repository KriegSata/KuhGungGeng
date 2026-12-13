import {useEffect, useId, useRef, useState} from 'react';
import {Camera, ChevronRight, History, ImagePlus, X} from 'lucide-react';
import ClassificationBuffer from './ClassificationBuffer';
import {cameraFilter, captureFrame, requiredAgreement, useLiveIdentification} from './liveIdentification';

function cameraError(error: unknown) {
  const name = error instanceof Error || error instanceof DOMException ? error.name : '';
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'Camera access was blocked. Allow it in your browser settings or open Shellfie in a browser tab.';
  }
  if (name === 'NotFoundError') return 'No camera was found. Connect a camera or upload a photo.';
  if (name === 'NotReadableError') return 'The camera may be busy. Close any other app using it and try again.';
  return 'The camera could not start. Try again or upload a photo.';
}

export default function CameraCapture({onClose, onPhoto, onUpload, onUsePhotoMode, live = false, geminiOptIn = false}: {
  onClose: () => void; onPhoto: (photo: File) => void; onUpload: () => void; live?: boolean;
  onUsePhotoMode: () => void; geminiOptIn?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const preview = useRef<HTMLVideoElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const recentButton = useRef<HTMLButtonElement>(null);
  const recentClose = useRef<HTMLButtonElement>(null);
  const headingId = useId();
  const recentId = useId();
  const recentHeadingId = useId();
  const [ready, setReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [cameraId, setCameraId] = useState('');
  const [nextCameraId, setNextCameraId] = useState('');
  const [offerPhoto, setOfferPhoto] = useState(false);
  const [recentOpen, setRecentOpen] = useState(false);
  const [seenRecentCount, setSeenRecentCount] = useState(0);
  const [removedRecentIds, setRemovedRecentIds] = useState<Set<string>>(() => new Set());
  const [overlay, setOverlay] = useState({width: 0, height: 0});
  const {tracks, message, recentCrabs} = useLiveIdentification(preview, live && ready && !error, geminiOptIn);
  const visibleRecentCrabs = recentCrabs.filter(crab => !removedRecentIds.has(crab.id));
  const hasRecentCrabs = recentCrabs.length > 0;
  const hasUnreadRecent = !recentOpen && seenRecentCount > 0 && recentCrabs.length > seenRecentCount;

  useEffect(() => {
    if (hasRecentCrabs) setRecentOpen(true);
  }, [hasRecentCrabs]);

  useEffect(() => {
    if (recentOpen) recentClose.current?.focus({preventScroll: true});
  }, [recentOpen]);

  useEffect(() => {
    if (!live || !ready || error || hasRecentCrabs) return;
    const timer = window.setTimeout(() => setOfferPhoto(true), 7000);
    return () => window.clearTimeout(timer);
  }, [live, ready, error, hasRecentCrabs]);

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

  function closeRecent(restoreFocus = true) {
    setSeenRecentCount(recentCrabs.length);
    setRecentOpen(false);
    if (restoreFocus) recentButton.current?.focus({preventScroll: true});
  }

  function removeRecent(id: string, button: HTMLButtonElement) {
    const row = button.closest('li');
    const adjacentRow = row?.nextElementSibling ?? row?.previousElementSibling;
    const nextButton = adjacentRow?.querySelector<HTMLButtonElement>('.camera-recent-remove');
    (nextButton ?? recentClose.current)?.focus({preventScroll: true});
    setRemovedRecentIds(previous => new Set(previous).add(id));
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
    if (live && recentOpen) closeRecent();
    else close();
  }}>
    <div className="camera-content">
      <header className="camera-toolbar">
        <h2 id={headingId}>{live ? 'Live crab identification' : 'Take a crab photo'}</h2>
        <div className="camera-toolbar-actions">
          {live && <button ref={recentButton} type="button" className="camera-recent-toggle"
            aria-label="Recent identifications" aria-expanded={recentOpen} aria-controls={recentId}
            aria-description={hasUnreadRecent ? 'New identifications' : undefined} data-unread={hasUnreadRecent || undefined}
            onClick={() => recentOpen ? closeRecent() : setRecentOpen(true)}>
            <History size={18} aria-hidden="true"/><span>Recent</span>
          </button>}
          <button type="button" autoFocus className="camera-close" aria-label="Close camera" onClick={close}><X size={20}/></button>
        </div>
      </header>
      <div ref={frame} className="camera-frame" data-ready={ready}>
        <video ref={preview} autoPlay muted playsInline aria-label="Live camera preview"
          style={{filter: cameraFilter}}
          onLoadedData={() => setReady(true)} onPlaying={() => setReady(true)}/>
        {live && ready && <div className="live-camera-overlay" style={overlay} aria-hidden="true">
          {tracks.map(({id, displayBounds: [left, top, right, bottom], name, agreement, decision, tentative, reason}) =>
            <div className="live-camera-box" key={id}
              data-confirmed={agreement >= requiredAgreement}
              data-tag-inside={top < .09}
              data-tag-right={left > .55}
              style={{left: `${left * 100}%`, top: `${top * 100}%`,
                width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%`}}>
              <span>{agreement >= requiredAgreement && name ? name
                : reason === 'gemini_checking' ? 'Checking species'
                : tentative ? 'Possible crab' : decision === 'unsure' ? 'Unsure' : 'CRAB'}</span>
            </div>)}
        </div>}
        {!ready && !error && <p role="status">Allow camera access to see the live preview.</p>}
        {!ready && error && <Camera size={32} aria-hidden="true"/>}
      </div>
      {error ? <p className="camera-message" role="alert">{error}</p>
        : live ? <p className="camera-message" role="status">{ready ? message : 'Live frames are checked without saving an observation.'}</p>
        : <p className="camera-message">Keep the whole crab in view.</p>}
      {live && ready && !error && <ClassificationBuffer tracks={tracks}/>}
      {(!live || error || (ready && (nextCameraId || (offerPhoto && !hasRecentCrabs)))) && <div className="camera-actions">
        {ready && nextCameraId && <button type="button" className="secondary" disabled={saving} onClick={() => {
          setReady(false);
          setError('');
          setOfferPhoto(false);
          setCameraId(nextCameraId);
          setNextCameraId('');
        }}>Switch camera</button>}
        {live && ready && !error && offerPhoto && !hasRecentCrabs &&
          <button type="button" className="secondary" onClick={onUsePhotoMode}>Take a photo</button>}
        {!live && <button type="button" className="primary" onClick={takePhoto} disabled={!ready || saving}>
          <Camera size={18} aria-hidden="true"/> {saving ? 'Saving photo…' : 'Capture photo'}
        </button>}
        {error && <button type="button" className="secondary" onClick={() => {close(); onUpload();}}>
          <ImagePlus size={18} aria-hidden="true"/> Upload instead
        </button>}
      </div>}
    </div>
    {live && <aside id={recentId} className="camera-recent-panel" aria-labelledby={recentHeadingId} hidden={!recentOpen}
      onBlur={event => {
        const next = event.relatedTarget;
        if (next && next !== recentButton.current && !event.currentTarget.contains(next)) closeRecent(false);
      }}>
      <header className="camera-recent-header">
        <h3 id={recentHeadingId}>Recent identifications</h3>
        <button type="button" ref={recentClose} className="camera-close" aria-label="Close recent identifications"
          onClick={() => closeRecent()}><X size={18} aria-hidden="true"/></button>
      </header>
      {visibleRecentCrabs.length ? <ul className="camera-recent-list">
        {visibleRecentCrabs.map(({id, speciesId, name}) => <li key={id}>
          <a href={`#/field-guide/${encodeURIComponent(speciesId)}`} onClick={close}>
            {name}<ChevronRight size={16} aria-hidden="true"/>
          </a>
          <button type="button" className="camera-recent-remove" aria-label={`Remove ${name} from recent identifications`}
            onClick={event => removeRecent(id, event.currentTarget)}><X size={16} aria-hidden="true"/></button>
        </li>)}
      </ul> : <p className="camera-recent-empty">Crabs you identify will appear here.</p>}
    </aside>}
  </dialog>;
}
