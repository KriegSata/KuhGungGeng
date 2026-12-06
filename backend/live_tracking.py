"""Bounded, session-isolated ByteTrack state for sampled camera frames."""
import os
import threading
import time
from types import SimpleNamespace

import numpy as np


class LiveTrackers:
    def __init__(self):
        self.entries = {}
        self.lock = threading.Lock()

    def update(self, owner, stream, detections, visible):
        # Import lazily: photo-only deployments do not need the tracking extras.
        os.environ["YOLO_AUTOINSTALL"] = "false"
        from ultralytics.engine.results import Boxes
        from ultralytics.trackers.byte_tracker import BYTETracker

        with self.lock:
            now = time.monotonic()
            self.entries = {key: value for key, value in self.entries.items() if now - value[0] < 30}
            key = (owner, stream)
            if key not in self.entries:
                if len(self.entries) >= 128:
                    del self.entries[min(self.entries, key=lambda item: self.entries[item][0])]
                args = SimpleNamespace(track_high_thresh=.5, track_low_thresh=.1,
                                       new_track_thresh=.5, track_buffer=3,
                                       match_thresh=.9, fuse_score=False)
                tracker = BYTETracker(args)
            else:
                _, tracker = self.entries[key]
            # Fixed coordinates keep normal and sharper frames in the same space.
            rows = [[*(np.asarray(item["bounds"]) * 1000),
                     item.get("detection_confidence", 1.0), 0] for item in detections]
            boxes = Boxes(np.asarray(rows, dtype=np.float32).reshape(-1, 6), (1000, 1000))
            tracks = tracker.update(boxes)
            self.entries[key] = (now, tracker)
            by_bounds = {tuple(item["bounds"]): item for item in visible}
            result = []
            for track in tracks:
                index = int(track[-1])
                subject = by_bounds.get(tuple(detections[index]["bounds"]))
                if subject is not None:
                    result.append({**subject, "track_id": int(track[4])})
            # Lost tracks stay internal; unverified and predicted boxes are never shown.
            return result
