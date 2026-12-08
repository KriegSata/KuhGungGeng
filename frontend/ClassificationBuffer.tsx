type BufferTrack = {id: number; decision?: string; buffer_duration_ms?: number; buffer_remaining_ms?: number | null};

export default function ClassificationBuffer({tracks}: {tracks: BufferTrack[]}) {
  const buffering = tracks.filter(track => track.decision === 'checking'
    && track.buffer_remaining_ms != null && (track.buffer_duration_ms ?? 0) > 0);
  if (!buffering.length) return null;
  return <div className="live-classification-buffers">
    {buffering.map(track => {
      const remaining = track.buffer_remaining_ms! / 1000;
      const duration = track.buffer_duration_ms! / 1000;
      return <div className="live-classification-buffer" key={track.id}>
        <p>Crab {track.id} · {remaining > 0 ? `${remaining.toFixed(1)} s remaining` : 'Confirming species…'}</p>
        <div className="live-classification-bar" role="progressbar"
          aria-label={`Classification buffer remaining for crab ${track.id}`}
          aria-valuemin={0} aria-valuemax={duration} aria-valuenow={remaining}
          aria-valuetext={remaining > 0 ? `${remaining.toFixed(1)} seconds remaining` : 'Waiting for confirmation'}>
          <div style={{transform: `scaleX(${Math.max(0, Math.min(1, remaining / duration))})`}}/>
        </div>
      </div>;
    })}
  </div>;
}
