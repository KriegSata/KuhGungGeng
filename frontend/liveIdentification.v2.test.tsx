import {act, cleanup, fireEvent, render, renderHook, screen, waitFor, within} from '@testing-library/react';
import {afterEach, expect, it, vi} from 'vitest';

const api = vi.hoisted(() => vi.fn());
vi.mock('./api', async importOriginal => ({...await importOriginal<object>(), api,
  startSession: vi.fn().mockResolvedValue(undefined)}));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  api.mockReset();
});

function mockFrameCapture() {
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => ({
    drawImage: vi.fn(), getImageData: () => ({width: 3, height: 3, data: new Uint8ClampedArray(36)}),
  }) as unknown as CanvasRenderingContext2D);
  vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(callback => callback(new Blob(['frame'])));
}

it('sends the v2 camera contract and displays server decisions without an extra browser vote', async () => {
  vi.stubEnv('VITE_LIVE_PIPELINE_V2', 'true');
  const {useLiveIdentification} = await import('./liveIdentification');
  vi.useFakeTimers();
  mockFrameCapture();
  const video = {videoWidth: 640, videoHeight: 480, paused: false, readyState: 4} as HTMLVideoElement;
  let respond = () => {};
  api.mockImplementation((_route: string, {body}: {body: FormData}) => new Promise(resolve => {
    const seq = Number(body.get('sequence'));
    respond = () => resolve({schema_version: 'shellfie.live.v2', sequence: seq, stream_generation: seq ? 'reset' : 'first', reason: null,
      subjects: seq >= 2 ? [] : [{track_id: 1, bounds: [.1, .1, .8, .8], decision: seq ? 'unsure' : 'identified',
        source: !seq && body.has('gemini_opt_in') ? 'gemini_assisted' : undefined,
        tentative: Boolean(seq), species_id: seq ? null : 'mud', name: seq ? null : 'Mud crab'}]});
  }));
  const preview = {current: video};
  const {result, rerender, unmount} = renderHook(({assist}) => useLiveIdentification(preview, true, assist),
    {initialProps: {assist: false}});
  await act(() => Promise.resolve());
  expect(api).toHaveBeenCalledOnce(); // no 100 ms sharpness burst before live requests
  await act(async () => respond());
  expect(result.current.tracks[0].agreement).toBe(3);
  expect(result.current.message).toBe('Mud crab');
  const [route, {body}] = api.mock.calls[0];
  expect(route).toBe('/live-identification-v2');
  expect(body.get('schema_version')).toBe('shellfie.live.v2');
  expect(body.get('sequence')).toBe('0');
  expect(body.has('gemini_opt_in')).toBe(false);
  expect(Number(body.get('capture_ms'))).toBeGreaterThanOrEqual(0);
  expect(body.get('stream_id')).toMatch(/^[0-9a-f-]{36}$/);
  await act(async () => {await vi.advanceTimersToNextTimerAsync();});
  expect(api.mock.calls[1][1].body.get('sequence')).toBe('1');
  await act(async () => respond());
  expect(result.current.tracks[0].agreement).toBe(0);
  expect(result.current.tracks[0].name).toBeNull();
  expect(result.current.message).toContain('Possible crab');
  await act(async () => {await vi.advanceTimersToNextTimerAsync();});
  await act(async () => respond());
  expect(result.current.tracks).toEqual([]);
  expect(result.current.message).toContain('No crab confirmed');
  rerender({assist: true});
  await act(() => Promise.resolve());
  const assistedBody = api.mock.lastCall?.[1].body as FormData;
  expect(assistedBody.get('gemini_opt_in')).toBe('true');
  expect(assistedBody.get('stream_id')).not.toBe(body.get('stream_id'));
  await act(async () => respond());
  expect(result.current.tracks[0].source).toBe('gemini_assisted');
  expect(result.current.message).toBe('Mud crab');
  unmount();
});

it('shows the classification buffer and opens Recent only on the first identification', async () => {
  vi.stubEnv('VITE_LIVE_PIPELINE_V2', 'true');
  const {default: App} = await import('./App');
  history.replaceState(null, '', '/#/field-guide');
  const stream = {getTracks: () => [], getVideoTracks: () => []};
  vi.stubGlobal('navigator', Object.create(window.navigator, {
    mediaDevices: {value: {getUserMedia: vi.fn().mockResolvedValue(stream)}},
  }));
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  mockFrameCapture();
  const species = {id: 'portunus-sanguinolentus', english_name: 'Three-spot swimming crab',
    scientific_name: 'Portunus sanguinolentus', names: [], sources: []};
  const swimmer = {track_id: 1, bounds: [.1, .1, .4, .4], decision: 'identified',
    species_id: species.id, name: species.english_name};
  const otherSwimmer = {...swimmer, track_id: 2, bounds: [.6, .1, .9, .4], source: 'gemini_assisted'};
  const buffering = {...swimmer, decision: 'checking', tentative: true, reason: 'buffering',
    buffer_duration_ms: 2000, buffer_remaining_ms: 1200, species_id: null, name: null};
  const frames = [[buffering], [swimmer], [swimmer, otherSwimmer], [swimmer, otherSwimmer]];
  const pending = new Map<number, () => void>();
  api.mockImplementation(async (route: string, options?: {body: FormData}) => {
    if (route === '/model') return {available: true, live_gemini_available: true};
    if (route === '/species') return {items: [species]};
    const sequence = Number(options?.body.get('sequence'));
    return new Promise(resolve => pending.set(sequence, () => resolve({schema_version: 'shellfie.live.v2',
      sequence, stream_generation: 'first', reason: null, subjects: frames[sequence] ?? []})));
  });
  async function deliver(sequence: number) {
    await waitFor(() => expect(pending.has(sequence)).toBe(true));
    await act(async () => pending.get(sequence)?.());
  }

  render(<App/>);
  const liveCamera = screen.getByRole('button', {name: 'Live camera'});
  await waitFor(() => expect(liveCamera).toBeEnabled());
  expect(screen.queryByText('Live camera sends selected crab crops to Google Gemini.')).not.toBeInTheDocument();
  fireEvent.click(liveCamera);
  const dialog = await screen.findByRole('dialog', {name: 'Live crab identification'});
  const camera = within(dialog);
  const video = camera.getByLabelText('Live camera preview');
  Object.defineProperties(video, {
    videoWidth: {value: 640}, videoHeight: {value: 480}, paused: {value: false}, readyState: {value: 4},
  });
  fireEvent.loadedData(video);
  await deliver(0);
  const liveFrame = api.mock.calls.find(([route]) => route === '/live-identification-v2');
  expect(liveFrame?.[1].body.get('gemini_opt_in')).toBe('true');
  expect(camera.queryByRole('checkbox')).not.toBeInTheDocument();
  expect(camera.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '1.2');
  const recent = camera.getByRole('button', {name: 'Recent identifications', expanded: false});

  await deliver(1);
  expect(camera.queryByRole('progressbar')).not.toBeInTheDocument();
  const panel = within(camera.getByRole('complementary', {name: 'Recent identifications'}));
  expect(panel.getByRole('link', {name: species.english_name})).toHaveAttribute('href', '#/field-guide/' + species.id);
  fireEvent(dialog, new Event('cancel', {cancelable: true}));
  expect(recent).toHaveFocus();

  await deliver(2);
  expect(recent).toHaveAttribute('aria-expanded', 'false');
  expect(recent).toHaveAttribute('data-unread', 'true');
  fireEvent.click(recent);
  const [removeFirst, removeOther] = panel.getAllByRole('button', {name: `Remove ${species.english_name} from recent identifications`});
  fireEvent.click(removeFirst);
  expect(removeOther).toHaveFocus();
  await deliver(3);
  fireEvent.click(panel.getByRole('link', {name: species.english_name}));
  expect(dialog).not.toBeInTheDocument();
  expect(await screen.findByRole('heading', {level: 1, name: species.english_name})).toBeVisible();
});
