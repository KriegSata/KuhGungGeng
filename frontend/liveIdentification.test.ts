import {describe, expect, it} from 'vitest';
import {acceptLiveGeneration, nextFrameDetail, parseLiveV2, requiredAgreement, updateTrackHistory, updateTracks} from './liveIdentification';

describe('server temporal decisions', () => {
  const subject = {track_id: 1, bounds: [.1, .1, .8, .8] as [number, number, number, number],
    species_id: 'mud', name: 'Mud crab', decision: 'identified' as const};
  const result = {schema_version: 'shellfie.live.v2', sequence: 5, stream_generation: 'camera-generation', subjects: [subject]};

  it('uses server decisions immediately and cannot vote a cached or unsure result into a label', () => {
    const first = updateTracks([], [subject], () => 99);
    expect(first[0].agreement).toBe(requiredAgreement);
    expect(updateTracks(first, [subject], () => 99)[0].agreement).toBe(requiredAgreement);
    const unsure = {...subject, species_id: null, name: null, decision: 'unsure' as const};
    expect(updateTracks(first, [unsure], () => 99)[0].agreement).toBe(0);
  });

  it('rejects stale responses and malformed or contradictory subject contracts', () => {
    expect(parseLiveV2(result, 5).subjects).toEqual([subject]);
    expect(() => parseLiveV2(result, 6)).toThrow();
    for (const patch of [{decision: 'unsure'}, {buffer_duration_ms: -1}, {buffer_remaining_ms: 2000},
      {buffer_duration_ms: 2000, buffer_remaining_ms: NaN}, {buffer_duration_ms: 2000, buffer_remaining_ms: 3000},
      {tentative: true}, {tentative: 'yes'}, {track_id: 0}, {bounds: [0, 0, Infinity, 1]},
      {bounds: [.8, 0, .2, 1]}, {name: null}, {decision: undefined}]) {
      expect(() => parseLiveV2({...result, subjects: [{...subject, ...patch}]}, 5)).toThrow();
    }
    expect(() => parseLiveV2({...result, subjects: [subject, subject]}, 5)).toThrow();
    expect(() => parseLiveV2({subjects: [subject]}, 5)).toThrow();
  });

  it('keeps tentative boxes unnamed even after repeated camera responses', () => {
    const tentative = {...subject, species_id: null, name: null, tentative: true, decision: 'checking' as const};
    const parsed = parseLiveV2({...result, subjects: [tentative]}, 5);
    let tracks = updateTracks([], parsed.subjects, () => 99);
    for (let frame = 0; frame < 10; frame++) tracks = updateTracks(tracks, parsed.subjects, () => 99);
    expect(tracks[0].name).toBeNull();
    expect(tracks[0].agreement).toBe(0);
  });

  it('clears browser identity history when the server resets a camera generation', () => {
    const history = new Map();
    updateTrackHistory(history, [subject], 0, () => 99);
    expect(acceptLiveGeneration(history, 'old', 'new')).toBe('new');
    expect(history.size).toBe(0);
    updateTrackHistory(history, [subject], 1, () => 99);
    acceptLiveGeneration(history, 'new', 'new');
    expect(history.size).toBe(1);
  });
});

describe('live tracking', () => {
  it('retains confirmation across short gaps but hides missing boxes and expires old identities', () => {
    const history = new Map();
    const crab = {track_id: 1, bounds: [.1, .1, .4, .4] as [number, number, number, number], species_id: 'mud', name: 'Mud crab'};
    expect(updateTrackHistory(history, [crab], 0, () => 99)[0].agreement).toBe(1);
    expect(updateTrackHistory(history, [], 500, () => 99)).toEqual([]);
    expect(updateTrackHistory(history, [crab], 1000, () => 99)[0].agreement).toBe(2);
    expect(updateTrackHistory(history, [crab], 1500, () => 99)[0].agreement).toBe(3);
    expect(updateTrackHistory(history, [{...crab, species_id: 'blue'}], 2000, () => 99)[0].agreement).toBe(1);
    expect(updateTrackHistory(history, [crab], 8000, () => 99)[0].agreement).toBe(1);
  });
  it('uses server track IDs across movement and resets species confirmation after a miss', () => {
    const crab = {track_id: 12, bounds: [.1, .1, .4, .4] as [number, number, number, number], species_id: 'mud', name: 'Mud crab'};
    const first = updateTracks([], [crab], () => 99);
    const moved = {...crab, bounds: [.6, .6, .9, .9] as typeof crab.bounds};
    const second = updateTracks(first, [moved], () => 99);
    expect(second[0].id).toBe(12);
    expect(second[0].displayBounds).toEqual(moved.bounds);
    expect(second[0].agreement).toBe(2);
    expect(updateTracks(second, [{...moved, track_id: 13}], () => 99)[0].agreement).toBe(1);
    expect(updateTracks(updateTracks(second, [], () => 99), [crab], () => 99)[0].agreement).toBe(1);
  });
  it('tries sharper frames after two misses and keeps that resolution for a recovered track', () => {
    const normal = {high: false, misses: 0};
    const miss = {subjects: [], reason: 'no_crab_detected'};
    const first = nextFrameDetail(normal, miss, true);
    const sharper = nextFrameDetail(first, miss, true);
    expect(first.high).toBe(false);
    expect(sharper.high).toBe(true);
    expect(nextFrameDetail(sharper, {subjects: [
      {bounds: [.1, .1, .9, .9], species_id: null, name: null},
    ], reason: null}, true)).toEqual(sharper);
    expect(nextFrameDetail(sharper, miss, true)).toEqual(normal);
    expect(nextFrameDetail(first, miss, false)).toEqual(normal);
    expect(nextFrameDetail(first, {subjects: [], reason: 'poor_image_quality'}, true)).toEqual(normal);
  });
  it('keeps separate tracks, resets disagreement, and removes missing subjects', () => {
    let id = 0;
    const nextId = () => ++id;
    const mud = {bounds: [.1, .1, .35, .4] as [number, number, number, number], species_id: 'mud', name: 'Mud crab'};
    const blue = {bounds: [.6, .5, .9, .8] as [number, number, number, number], species_id: 'blue', name: 'Blue crab'};
    const first = updateTracks([], [mud, blue], nextId);
    const second = updateTracks(first, [blue, mud], nextId);
    const third = updateTracks(second, [mud, blue], nextId);
    expect(third.map(track => [track.id, track.agreement])).toEqual([[1, requiredAgreement], [2, requiredAgreement]]);
    const changed = updateTracks(third, [{...mud, species_id: 'different'}], nextId);
    expect(changed.map(track => [track.id, track.agreement])).toEqual([[1, 1]]);
    const uncertain = updateTracks(third, [{...mud, species_id: null, name: null}], nextId);
    expect(uncertain.map(track => [track.id, track.agreement])).toEqual([[1, 0]]);
    expect(updateTracks(uncertain, [mud], nextId)[0].agreement).toBe(1);
    expect(updateTracks(changed, [], nextId)).toEqual([]);
    expect(updateTracks([], [mud], nextId)[0].id).toBe(3);
  });
  it('smooths box jitter and resets confirmation when two tracks overlap the same detection', () => {
    let id = 0;
    const nextId = () => ++id;
    const crab = {bounds: [.1, .1, .4, .4] as [number, number, number, number], species_id: 'mud', name: 'Mud crab'};
    const moved = {...crab, bounds: [.14, .1, .44, .4] as typeof crab.bounds};
    const original = updateTracks([], [crab], nextId);
    const tracked = updateTracks(original, [moved], nextId);
    expect(tracked[0].bounds).toEqual(moved.bounds);
    expect(tracked[0].displayBounds[0]).toBeCloseTo(.13);
    const crossing = updateTracks([], [crab, moved], nextId);
    const middle = {...crab, bounds: [.12, .1, .42, .4] as typeof crab.bounds};
    expect(updateTracks(crossing, [middle], nextId)[0].agreement).toBe(1);
  });
});
