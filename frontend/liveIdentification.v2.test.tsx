import {act, cleanup, renderHook} from '@testing-library/react';
import {afterEach, expect, it, vi} from 'vitest';

const api = vi.hoisted(() => vi.fn());
vi.mock('./api', async importOriginal => ({...await importOriginal<object>(), api,
  startSession: vi.fn().mockResolvedValue(undefined)}));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

it('sends the v2 camera contract and displays server decisions without an extra browser vote', async () => {
  vi.stubEnv('VITE_LIVE_PIPELINE_V2', 'true');
  const {useLiveIdentification} = await import('./liveIdentification');
  vi.useFakeTimers();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => ({
    drawImage: vi.fn(), getImageData: () => ({width: 3, height: 3, data: new Uint8ClampedArray(36)}),
  }) as unknown as CanvasRenderingContext2D);
  vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(callback => callback(new Blob(['frame'])));
  const video = {videoWidth: 640, videoHeight: 480, paused: false, readyState: 4} as HTMLVideoElement;
  api.mockImplementation(async (_route: string, {body}: {body: FormData}) => {
    const seq = Number(body.get('sequence'));
    return {schema_version: 'shellfie.live.v2', sequence: seq, stream_generation: seq ? 'reset' : 'first', reason: null,
<<<<<<< HEAD
      subjects: seq >= 2 ? [] : [{track_id: 1, bounds: [.1, .1, .8, .8], decision: seq ? 'unsure' : 'identified',
        tentative: Boolean(seq), species_id: seq ? null : 'mud', name: seq ? null : 'Mud crab'}]};
  });
  const preview = {current: video};
  const {result, unmount} = renderHook(() => useLiveIdentification(preview, true));
  await act(async () => {await vi.advanceTimersByTimeAsync(0);});
  expect(api).toHaveBeenCalledOnce(); // no 100 ms sharpness burst before live requests
=======
      subjects: [{track_id: 1, bounds: [.1, .1, .8, .8], decision: seq ? 'unsure' : 'identified',
        source: !seq && body.get('gemini_opt_in') ? 'gemini_assisted' : undefined,
        species_id: seq ? null : 'mud', name: seq ? null : 'Mud crab'}]};
  });
  const preview = {current: video};
  const {result, rerender, unmount} = renderHook(({assist}) => useLiveIdentification(preview, true, assist),
    {initialProps: {assist: false}});
  await act(async () => {await vi.advanceTimersByTimeAsync(110);});
>>>>>>> JiantestingUI
  expect(result.current.tracks[0].agreement).toBe(3);
  expect(result.current.message).toBe('Mud crab');
  const [route, {body}] = api.mock.calls[0];
  expect(route).toBe('/live-identification-v2');
  expect(body.get('schema_version')).toBe('shellfie.live.v2');
  expect(body.get('sequence')).toBe('0');
  expect(body.has('gemini_opt_in')).toBe(false);
  expect(Number(body.get('capture_ms'))).toBeGreaterThanOrEqual(0);
  expect(body.get('stream_id')).toMatch(/^[0-9a-f-]{36}$/);
  await act(async () => {await vi.advanceTimersByTimeAsync(250);});
  expect(api.mock.calls[1][1].body.get('sequence')).toBe('1');
  expect(result.current.tracks[0].agreement).toBe(0);
  expect(result.current.tracks[0].name).toBeNull();
<<<<<<< HEAD
  expect(result.current.message).toContain('Possible crab');
  await act(async () => {await vi.advanceTimersByTimeAsync(250);});
  expect(result.current.tracks).toEqual([]);
  expect(result.current.message).toContain('No crab confirmed');
=======
  expect(result.current.message).toContain('Unsure');
  rerender({assist: true});
  await act(async () => {await vi.advanceTimersByTimeAsync(110);});
  const assistedBody = api.mock.calls[2][1].body as FormData;
  expect(assistedBody.get('gemini_opt_in')).toBe('true');
  expect(assistedBody.get('stream_id')).not.toBe(body.get('stream_id'));
  expect(result.current.message).toBe('Mud crab (Gemini-assisted)');
>>>>>>> JiantestingUI
  unmount();
});
