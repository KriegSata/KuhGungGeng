import {useEffect, useState} from 'react';
import type {RefObject} from 'react';
import {api, ApiError, startSession} from './api';

type Bounds = [number, number, number, number];
type Subject = {bounds: Bounds; species_id: string | null; name: string | null};
type Track = Subject & {id: number; agreement: number};
type LiveResult = {subjects: Subject[]; reason: string | null};
type FrameDetail = {high: boolean; misses: number};

export const requiredAgreement = 3;
const normalDetail: FrameDetail = {high: false, misses: 0};

export function nextFrameDetail(current: FrameDetail, result: LiveResult, canUseMoreDetail: boolean): FrameDetail {
  if (!canUseMoreDetail) return normalDetail;
  if (result.subjects.length) return {high: current.high, misses: 0};
  if (result.reason === 'poor_image_quality') return normalDetail;
  if (current.high) return normalDetail;
  return current.misses >= 1 ? {high: true, misses: 0} : {high: false, misses: current.misses + 1};
}

function overlap(a: Bounds, b: Bounds) {
  const area = (box: Bounds) => (box[2] - box[0]) * (box[3] - box[1]);
  const shared = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]))
    * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
  return shared / (area(a) + area(b) - shared);
}

export function updateTracks(previous: Track[], subjects: Subject[], nextId: () => number): Track[] {
  const matches = subjects.flatMap((subject, index) => previous.map((track, prior) => ({
    index, prior, score: overlap(subject.bounds, track.bounds),
  }))).filter(match => match.score >= .25).sort((a, b) => b.score - a.score);
  const assigned = new Map<number, Track>();
  const used = new Set<number>();
  for (const {index, prior} of matches) {
    if (assigned.has(index) || used.has(prior)) continue;
    assigned.set(index, previous[prior]);
    used.add(prior);
  }
  return subjects.map((subject, index) => {
    const track = assigned.get(index);
    return {...subject, id: track?.id ?? nextId(),
      agreement: !subject.species_id ? 0 : track?.species_id === subject.species_id ? track.agreement + 1 : 1};
  });
}

export function captureFrame(video: HTMLVideoElement, maxSize: number, quality: number, minSide = 0, maxBytes = Infinity) {
  const canvas = document.createElement('canvas');
  const {videoWidth: width, videoHeight: height} = video;
  const scale = Math.min(maxSize / Math.max(width, height), Math.max(1, minSide / Math.min(width, height)));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  return new Promise<Blob>((resolve, reject) => {
    if (Math.min(canvas.width, canvas.height) < minSide) {
      reject(new Error('The camera frame is too narrow. Try a wider camera view.'));
      return;
    }
    const context = canvas.getContext('2d');
    if (!context || !canvas.width || !canvas.height) {
      reject(new Error('Could not capture a camera frame.'));
      return;
    }
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    const encode = (compression: number) => canvas.toBlob(blob => {
      if (!blob) {
        reject(new Error('Could not capture a camera frame.'));
      } else if (blob.size <= maxBytes) {
        resolve(blob);
      } else if (compression > .72) {
        encode(.72);
      } else {
        reject(new Error('The camera frame is too large. Checking a smaller frame next.'));
      }
    }, 'image/jpeg', compression);
    encode(quality);
  });
}

async function identifyFrame(body: FormData, signal: AbortSignal) {
  const init = {method: 'POST', body, signal};
  try {
    return await api<LiveResult>('/live-identification', init);
  } catch (error) {
    if (!(error instanceof ApiError) || (error.status !== 401
      && !(error.status === 403 && error.message === 'CSRF check failed'))) throw error;
    await startSession(true);
    return api<LiveResult>('/live-identification', init);
  }
}

function retryMessage(error: unknown, timedOut: boolean, captured: boolean) {
  if (timedOut) return 'The model is taking longer than expected. Trying another frame…';
  if (error instanceof ApiError) {
    if (error.status === 404) return 'This server does not have live crab identification. Open the current Shellfie app or close the live camera and choose Take a photo.';
    if (error.status === 429) return 'Camera checks paused. Resuming shortly.';
    if (error.status === 503) return `${error.message} Trying another frame…`;
    if (error.status === 403 && error.message === 'Origin not permitted') return 'Open Shellfie from its configured local address to check camera frames.';
    return `${error.message} (HTTP ${error.status})`;
  }
  if (!captured) return error instanceof Error ? error.message : 'The camera frame could not be read.';
  return 'Could not reach Shellfie for a camera check. Retrying…';
}

export function useLiveIdentification(preview: RefObject<HTMLVideoElement | null>, enabled: boolean) {
  const [tracks, setTracks] = useState<Track[]>([]);
  const [message, setMessage] = useState('Checking for crabs…');

  useEffect(() => {
    if (!enabled) return;
    let stopped = false;
    let latest: Track[] = [];
    let identity = 0;
    let timer: number;
    let expires: number;
    let request: AbortController | undefined;
    let detail = normalDetail;

    function clearTracks() {
      latest = [];
      detail = normalDetail;
      setTracks([]);
    }

    async function sample() {
      const video = preview.current;
      if (stopped) return;
      if (document.hidden || !video?.videoWidth || video.paused || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
        clearTracks();
        timer = window.setTimeout(sample, 1250);
        return;
      }
      
      const nextSampleAt = performance.now() + 1150;
      let retryDelay: number | undefined;
      let captured = false;
      let timedOut = false;
      const controller = new AbortController();
      request = controller;
      const timeout = window.setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, 20_000);
      try {
        if (detail.high && !latest.length) setMessage('Checking a sharper frame…');
        const frame = await captureFrame(video, detail.high ? 2048 : 960, detail.high ? .9 : .86, 224, 1024 * 1024);
        captured = true;
        if (stopped || document.hidden) return;
        await startSession();
        const body = new FormData();
        body.append('file', frame, 'live-frame.jpg');
        const result = await identifyFrame(body, controller.signal);
        if (stopped || document.hidden) return;
        detail = nextFrameDetail(detail, result, Math.max(video.videoWidth, video.videoHeight) > 960);
        latest = updateTracks(latest, result.subjects, () => ++identity);
        setTracks(latest);
        const names = [...new Set(latest.filter(track => track.agreement >= requiredAgreement).map(track => track.name))];
        const touchesEdge = latest.some(({bounds: [left, top, right, bottom]}) =>
          left <= .02 || top <= .02 || right >= .98 || bottom >= .98);
        setMessage(names.length ? names.join(', ')
          : touchesEdge ? 'Move back to fit the whole crab in view.'
          : latest.length ? 'Crab detected. Hold steady while checking the species.'
          : result.reason === 'poor_image_quality' ? 'Hold steady, move closer, and aim for even light.'
          : 'No crab confirmed. Keep the whole crab in view.');
        window.clearTimeout(expires);
        expires = window.setTimeout(() => {
          clearTracks();
          setMessage('Checking for crabs…');
        }, 5000);
      } catch (error) {
        if (stopped || document.hidden) return;
        clearTracks();
        window.clearTimeout(expires);
        const limited = error instanceof ApiError && error.status === 429;
        const missingRoute = error instanceof ApiError && error.status === 404;
        setMessage(retryMessage(error, timedOut, captured));
        console.warn('Shellfie live camera check failed', {
          stage: captured ? 'request' : 'capture',
          status: error instanceof ApiError ? error.status : undefined,
          requestId: error instanceof ApiError ? error.requestId : undefined,
          error,
        });
        if (missingRoute) stopped = true;
        retryDelay = limited ? 60_000 : 2500;
      } finally {
        window.clearTimeout(timeout);
        request = undefined;
        if (!stopped) {
          timer = window.setTimeout(sample, retryDelay ?? Math.max(0, nextSampleAt - performance.now()));
        }
      }
    }

    function onVisibilityChange() {
      if (!document.hidden) return;
      request?.abort();
      clearTracks();
    }

    document.addEventListener('visibilitychange', onVisibilityChange);
    void sample();
    return () => {
      stopped = true;
      request?.abort();
      window.clearTimeout(timer);
      window.clearTimeout(expires);
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [enabled, preview]);

  return {tracks, message};
}
