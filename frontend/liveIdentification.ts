import {useEffect, useState} from 'react';
import type {RefObject} from 'react';
import {api, ApiError, startSession} from './api';

type Bounds = [number, number, number, number];
type Subject = {track_id?: number; bounds: Bounds; species_id: string | null; name: string | null;
  tentative?: boolean;
  reason?: string;
  buffer_duration_ms?: number;
  buffer_remaining_ms?: number | null;
  decision?: 'identified' | 'checking' | 'unsure';
  source?: 'gemini_assisted'};
type Track = Subject & {id: number; agreement: number; displayBounds: Bounds};
type RecentCrab = {id: string; speciesId: string; name: string};
type LiveResult = {subjects: Subject[]; reason: string | null};
type LiveV2Result = LiveResult & {schema_version: 'shellfie.live.v2'; sequence: number; stream_generation: string};
type FrameDetail = {high: boolean; misses: number};

export const requiredAgreement = 3;
export const cameraFilter = 'saturate(1.25)';
const useV2 = import.meta.env.VITE_LIVE_PIPELINE_V2 === 'true';
export const liveGeminiSupported = useV2;
const normalDetail: FrameDetail = {high: false, misses: 0};

export function parseLiveV2(value: unknown, sequence: number): LiveV2Result {
  const result = value as Partial<LiveV2Result> | null;
  if (!result || result.schema_version !== 'shellfie.live.v2' || result.sequence !== sequence
    || typeof result.stream_generation !== 'string' || !result.stream_generation
    || !Array.isArray(result.subjects) || result.subjects.length > 50) throw new Error('Invalid live response');
  const ids = new Set<number>();
  for (const subject of result.subjects) {
    if (!subject || !Number.isSafeInteger(subject.track_id) || subject.track_id! < 1 || ids.has(subject.track_id!)
      || !Array.isArray(subject.bounds) || subject.bounds.length !== 4
      || !subject.bounds.every(edge => Number.isFinite(edge) && edge >= 0 && edge <= 1)
      || subject.bounds[0] >= subject.bounds[2] || subject.bounds[1] >= subject.bounds[3]
      || !['identified', 'checking', 'unsure'].includes(subject.decision ?? '')
      || (subject.tentative !== undefined && typeof subject.tentative !== 'boolean')
      || (subject.tentative === true && subject.decision === 'identified')
      || (subject.buffer_duration_ms !== undefined && (!Number.isFinite(subject.buffer_duration_ms) || subject.buffer_duration_ms < 0))
      || (subject.buffer_remaining_ms != null && (!Number.isFinite(subject.buffer_remaining_ms)
        || subject.buffer_remaining_ms < 0 || subject.buffer_duration_ms === undefined
        || subject.buffer_remaining_ms > subject.buffer_duration_ms || subject.decision !== 'checking'))
      || (subject.source !== undefined && (subject.source !== 'gemini_assisted' || subject.decision !== 'identified'))
      || (subject.decision === 'identified'
        ? typeof subject.species_id !== 'string' || !subject.species_id || typeof subject.name !== 'string' || !subject.name
        : subject.species_id !== null || subject.name !== null)) throw new Error('Invalid live subject');
    ids.add(subject.track_id!);
  }
  return result as LiveV2Result;
}

export function acceptLiveGeneration(history: Map<number, {track: Track; seen: number}>,
  previous: string | undefined, current: string) {
  if (previous !== current) history.clear();
  return current;
}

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
  if (subjects.every(subject => subject.track_id !== undefined)) {
    return subjects.map(subject => {
      const prior = previous.find(track => track.id === subject.track_id);
      const displayBounds = prior && prior.species_id === subject.species_id && overlap(prior.bounds, subject.bounds) >= .5
        ? subject.bounds.map((edge, i) => edge * .75 + prior.displayBounds[i] * .25) as Bounds
        : subject.bounds;
      return {...subject, id: subject.track_id!, displayBounds,
        agreement: subject.decision !== undefined
          ? subject.decision === 'identified' ? requiredAgreement : 0
          : !subject.species_id ? 0 : prior?.species_id === subject.species_id ? prior.agreement + 1 : 1};
    });
  }
  const matches = subjects.flatMap((subject, index) => previous.map((track, prior) => ({
    index, prior, score: overlap(subject.bounds, track.bounds),
  }))).filter(match => match.score >= .25).sort((a, b) => b.score - a.score);
  const assigned = new Map<number, Track>();
  const used = new Set<number>();
  for (const {index, prior} of matches) {
    if (assigned.has(index) || used.has(prior)) continue;
    const score = overlap(subjects[index].bounds, previous[prior].bounds);
    if (matches.some(other => (other.index === index) !== (other.prior === prior)
      && other.score >= score - .1)) continue;
    assigned.set(index, previous[prior]);
    used.add(prior);
  }
  return subjects.map((subject, index) => {
    const track = assigned.get(index);
    const displayBounds = track && track.species_id === subject.species_id
      ? subject.bounds.map((edge, i) => edge * .75 + track.displayBounds[i] * .25) as Bounds
      : subject.bounds;
    return {...subject, displayBounds, id: track?.id ?? nextId(),
      agreement: !subject.species_id ? 0 : track?.species_id === subject.species_id ? track.agreement + 1 : 1};
  });
}

export function updateTrackHistory(history: Map<number, {track: Track; seen: number}>,
  subjects: Subject[], now: number, nextId: () => number): Track[] {
  for (const [id, item] of history) {
    if (now - item.seen > 5000) history.delete(id);
  }
  const tracks = updateTracks([...history.values()].map(item => item.track), subjects, nextId);
  for (const track of tracks) history.set(track.id, {track, seen: now});
  return tracks;
}

function sharpness(pixels: ImageData) {
  const {data, width, height} = pixels;
  const gray = new Float32Array(width * height);
  for (let i = 0; i < gray.length; i++) {
    gray[i] = .299 * data[4 * i] + .587 * data[4 * i + 1] + .114 * data[4 * i + 2];
  }
  let energy = 0;
  for (let y = 1; y < height - 1; y++) {
    for (let x = 1; x < width - 1; x++) {
      const i = y * width + x;
      const laplacian = 4 * gray[i] - gray[i - 1] - gray[i + 1] - gray[i - width] - gray[i + width];
      energy += laplacian ** 2;
    }
  }
  return energy;
}

export async function captureFrame(video: HTMLVideoElement, maxSize: number, quality: number,
  minSide = 0, maxBytes = Infinity, burstSamples = 2, signal?: AbortSignal) {
  signal?.throwIfAborted();
  const canvas = document.createElement('canvas');
  const {videoWidth: width, videoHeight: height} = video;
  const scale = Math.min(maxSize / Math.max(width, height), Math.max(1, minSide / Math.min(width, height)));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  if (Math.min(canvas.width, canvas.height) < minSide) {
    throw new Error('The camera frame is too narrow. Try a wider camera view.');
  }
  const context = canvas.getContext('2d');
  if (!context || !canvas.width || !canvas.height) throw new Error('Could not capture a camera frame.');
  context.filter = cameraFilter;
  const draw = () => context.drawImage(video, 0, 0, canvas.width, canvas.height);
  draw();
  if (signal && burstSamples > 0) {
    const thumbnail = document.createElement('canvas');
    const scale = 128 / Math.max(width, height);
    thumbnail.width = Math.max(3, Math.round(width * scale));
    thumbnail.height = Math.max(3, Math.round(height * scale));
    const probe = thumbnail.getContext('2d', {willReadFrequently: true});
    if (probe) {
      const score = () => {
        probe.drawImage(video, 0, 0, thumbnail.width, thumbnail.height);
        return sharpness(probe.getImageData(0, 0, thumbnail.width, thumbnail.height));
      };
      let best = score();
      for (let sample = 0; sample < burstSamples; sample++) {
        await new Promise<void>(resolve => window.setTimeout(resolve, 50));
        signal.throwIfAborted();
        if (video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || video.paused) break;
        const candidate = score();
        if (candidate >= best) {
          best = candidate;
          draw();
        }
      }
    }
  }
  return new Promise<Blob>((resolve, reject) => {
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
  const route = useV2 ? '/live-identification-v2' : '/live-identification';
  try {
    return await api<LiveResult>(route, init);
  } catch (error) {
    if (!(error instanceof ApiError) || (error.status !== 401
      && !(error.status === 403 && error.message === 'CSRF check failed'))) throw error;
    await startSession(true);
    return api<LiveResult>(route, init);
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

export function useLiveIdentification(preview: RefObject<HTMLVideoElement | null>, enabled: boolean, geminiOptIn = false) {
  const [tracks, setTracks] = useState<Track[]>([]);
  const [recentCrabs, setRecentCrabs] = useState<RecentCrab[]>([]);
  const [message, setMessage] = useState('Checking for crabs…');

  useEffect(() => {
    if (!enabled) return;
    setTracks([]);
    setMessage('Checking for crabs…');
    let stopped = false;
    let latest: Track[] = [];
    const history = new Map<number, {track: Track; seen: number}>();
    let identity = 0;
    let streamId = crypto.randomUUID();
    let sequence = 0;
    let generation: string | undefined;
    let timer: number;
    let expires: number;
    let request: AbortController | undefined;
    let detail = normalDetail;

    function clearTracks() {
      history.clear();
      streamId = crypto.randomUUID();
      sequence = 0;
      generation = undefined;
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
        const frame = await captureFrame(video, detail.high ? 2048 : 960, detail.high ? .9 : .86,
          224, 1024 * 1024, useV2 ? 0 : 2, controller.signal);
        captured = true;
        if (stopped || document.hidden) return;
        await startSession();
        const body = new FormData();
        body.append('file', frame, 'live-frame.jpg');
        body.append('stream_id', streamId);
        const sentSequence = sequence++;
        if (useV2) {
          body.append('schema_version', 'shellfie.live.v2');
          body.append('sequence', String(sentSequence));
          body.append('capture_ms', String(performance.now()));
          if (geminiOptIn) body.append('gemini_opt_in', 'true');
        }
        const response = await identifyFrame(body, controller.signal);
        const result = useV2 ? parseLiveV2(response, sentSequence) : response;
        if (stopped || document.hidden) return;
        if (useV2) generation = acceptLiveGeneration(history, generation, (result as LiveV2Result).stream_generation);
        detail = nextFrameDetail(detail, result, Math.max(video.videoWidth, video.videoHeight) > 960);
        latest = updateTrackHistory(history, result.subjects, performance.now(), () => ++identity);
        setTracks(latest);
        const confirmed = latest.flatMap(({id, species_id, name, agreement}) =>
          agreement >= requiredAgreement && species_id && name
            ? [{id: JSON.stringify([streamId, generation, id, species_id]), speciesId: species_id, name}]
            : []);
        if (confirmed.length) {
          setRecentCrabs(previous => {
            const existing = new Set(previous.map(crab => crab.id));
            const added = confirmed.filter(crab => !existing.has(crab.id));
            return added.length ? [...added, ...previous] : previous;
          });
        }
        const names = [...new Set(confirmed.map(crab => crab.name))];
        const touchesEdge = latest.some(({bounds: [left, top, right, bottom]}) =>
          left <= .02 || top <= .02 || right >= .98 || bottom >= .98);
        setMessage(names.length ? names.join(', ')
          : latest.some(track => track.decision === 'checking' && track.reason === 'buffering')
            ? 'Hold steady. Gathering evidence before identifying the species.'
          : latest.some(track => track.reason === 'gemini_checking') ? 'Checking the species. Hold the crab in view.'
          : latest.some(track => track.tentative) ? 'Possible crab. Keep the whole crab in view; species not confirmed.'
          : latest.some(track => track.decision === 'unsure') ? 'Unsure. Keep the whole crab in view for another check.'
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
          timer = window.setTimeout(sample, retryDelay ?? 0);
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
  }, [enabled, preview, geminiOptIn]);

  return {tracks, message, recentCrabs};
}
