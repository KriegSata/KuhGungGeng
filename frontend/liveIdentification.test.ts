import {describe, expect, it} from 'vitest';
import {requiredAgreement, updateTracks} from './liveIdentification';

describe('live tracking', () => {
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
});
