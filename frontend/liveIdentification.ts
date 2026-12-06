import {useEffect, useState} from 'react';
import type {RefObject} from 'react';
import {api, ApiError, startSession} from './api';

type Bounds = [number, number, number, number];
type Subject = {bounds: Bounds; species_id: string | null; name: string | null};
type Track = Subject & {id: number; agreement: number};
type LiveResult = {subjects: Subject[]; reason: string | null};

export const requiredAgreement = 3;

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

export function captureFrame(video: HTMLVideoElement, maxSize: number, quality: number) {
  const canvas = document.createElement('canvas');
  const scale = Math.min(1, maxSize / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  return new Promise<Blob>((resolve, reject) => {
    const context = canvas.getContext('2d');
    if (!context || !canvas.width || !canvas.height) {
      reject(new Error('Could not capture a camera frame.'));
      return;
    }
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('Could not capture a camera frame.')),
      'image/jpeg', quality);
  });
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

    function clearTracks() {
      latest = [];
      setTracks([]);
    }

    async function sample() {
      const video = preview.current;
      if (stopped) return;
      if (document.hidden || !video?.videoWidth || video.paused) {
        clearTracks();
        timer = window.setTimeout(sample, 1250);
        return;
      }
      let delay = 1250;
      request = new AbortController();
      const timeout = window.setTimeout(() => request?.abort(), 8000);
      try {
        await startSession();
        const frame = await captureFrame(video, 720, .82);
        if (stopped || document.hidden) return;
        const body = new FormData();
        body.append('file', frame, 'live-frame.jpg');
        const result = await api<LiveResult>('/live-identification', {method: 'POST', body, signal: request.signal});
        if (stopped || document.hidden) return;
        latest = updateTracks(latest, result.subjects, () => ++identity);
        setTracks(latest);
        const names = [...new Set(latest.filter(track => track.agreement >= requiredAgreement).map(track => track.name))];
        setMessage(names.length ? names.join(', ') : latest.length ? 'Crab detected. Checking species…'
          : result.reason === 'poor_image_quality' ? 'Hold steady and use even light.'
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
        setMessage(limited ? 'Camera checks paused. Resuming shortly.' : 'Camera check interrupted. Retrying…');
        delay = limited ? 60_000 : 2500;
      } finally {
        window.clearTimeout(timeout);
        request = undefined;
        if (!stopped) timer = window.setTimeout(sample, delay);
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
