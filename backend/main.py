import hashlib
from io import BytesIO
import json
import os
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image
from sqlalchemy import select, text
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Settings
from .crab_guard import CONFIG as DETECTOR_CONFIG, POLICY_VERSION, CrabValidationUnavailable, LocalCrabDetector, predict_subjects
from .db import Audit, Base, DatasetItem, Feedback, Prediction, SessionRecord, Species, Upload, database
from .images import sanitize, scan
from .inference import Inference
from .live_decisions import FrameOrderError, LiveBusy, LivePolicy
from .live_pipeline import LiveModelAdapter, LivePipeline
from .species_facts import enrich
from .schemas import DatasetSubmission, FeedbackRequest, PredictRequest, ReviewRequest, SAFETY_WARNING


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def validated_result(result: dict) -> dict:
    """Apply the current display policy to both new and saved observations."""
    if result.get("reason") == "poor_image_quality" and not result.get("subjects"):
        return {**result, "candidates": []}
    if ((result.get("candidates") or result.get("status") == "identified")
            and result.get("image_validation") != {"passed": True, "policy_version": POLICY_VERSION}):
        return {**result, "status": "insufficient_information", "reason": "crab_validation_required",
                "candidates": [], "ood": {"detected": None, "score": None, "method": "not_evaluated"}}
    return result


def public_prediction(result: dict, required_model_version: str | None = None) -> dict:
    """Publish a crab label or box only when verification and classification agree."""
    result = validated_result(result)
    if (required_model_version and result["status"] == "identified"
            and result.get("model_version") != required_model_version):
        result = {**result, "status": "insufficient_information", "reason": "crab_validation_required"}
    subjects = [subject for subject in result.get("subjects", [])
                if subject["status"] == "identified" and subject["candidates"]]
    if result["status"] == "identified" and subjects:
        return {**result, "subjects": subjects}
    reason = result.get("reason")
    if reason in {"ambiguous_species", "out_of_distribution"} or result["status"] == "identified":
        reason = "crab_not_confirmed"
    elif reason == "multiple_crabs_in_views":
        reason = "multiple_subjects_in_views"
    return {**result, "status": "insufficient_information", "reason": reason,
            "candidates": [], "subjects": [],
            "image_validation": {"passed": False, "policy_version": POLICY_VERSION}}


def combine_views(views: list[tuple[Upload, dict]]) -> tuple[Upload, dict]:
    item, primary = views[0]
    usable = [(upload, result) for upload, result in views
              if len(result.get("subjects", [])) == 1 and result["candidates"]]
    multiple_crabs = any(len(result.get("subjects", [])) > 1 for _, result in views)
    if usable:
        item, primary = usable[0]
    elif any(result.get("subjects") for _, result in views):
        item, primary = next((upload, result) for upload, result in views if result.get("subjects"))
    conflict = len({result["candidates"][0]["species_id"] for _, result in usable}) > 1
    if multiple_crabs or conflict:
        primary = {**primary, "status": "insufficient_information",
                   "reason": "multiple_crabs_in_views" if multiple_crabs else "conflicting_views",
                   "candidates": [], "subjects": []}
    return item, primary


def create_app(settings: Settings | None = None):
    settings = settings or Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    uploads_dir = settings.data_dir / "uploads"
    uploads_dir.mkdir(exist_ok=True)
    engine, sessions = database(settings.database_url)
    limiter = defaultdict(deque)
    limiter_lock = threading.Lock()
    inference_lock = threading.BoundedSemaphore(2)
    from .live_tracking import LiveTrackers
    live_trackers = LiveTrackers()
    live_pipeline = LivePipeline(LivePolicy(alpha=settings.live_temporal_alpha,
        confidence=settings.live_species_confidence, margin=settings.live_species_margin,
        asian_shore_confidence=settings.live_asian_shore_confidence,
        asian_shore_margin=settings.live_asian_shore_margin,
        species_detection_confidence=settings.live_species_detection_confidence,
        minimum_updates=settings.live_minimum_updates, classify_interval=settings.live_classify_interval,
        buffer_seconds=settings.live_buffer_seconds,
        track_high_thresh=settings.live_track_high_thresh, track_low_thresh=settings.live_track_low_thresh,
        new_track_thresh=settings.live_new_track_thresh, track_buffer=settings.live_track_buffer))

    @asynccontextmanager
    async def lifespan(app):
        if settings.app_env == "production":
            if settings.experimental_classifier:
                raise RuntimeError("Experimental classifiers are for local development only")
            if not settings.clamav_host or len(settings.admin_api_key) < 32 or not settings.model_manifest:
                raise RuntimeError("Production requires ClamAV, a 32+ character admin key, and a validated model bundle")
            if any(not origin.startswith("https://") for origin in settings.origins):
                raise RuntimeError("Production origins must use HTTPS")
        Base.metadata.create_all(engine)
        with sessions.begin() as db:
            documents = json.loads((Path(__file__).parent / "seed" / "species.json").read_text(encoding="utf-8"))
            if settings.experimental_classifier:
                from .classifier_catalog import documents as classifier_documents
                documents.extend(classifier_documents())
            for document in documents:
                record = db.get(Species, document["id"])
                if record:
                    record.document = enrich(record.document)
                else:
                    db.add(Species(id=document["id"], document=enrich(document)))
        with sessions() as db:
            ids = set(db.scalars(select(Species.id)).all())
        app.state.detector = None
        app.state.detector_confidence = None
        detector_config = None
        detector_checkpoint = settings.experimental_crab_detector.strip()
        uses_bundle = bool(settings.model_manifest) and not settings.experimental_classifier
        if (settings.experimental_classifier and not detector_checkpoint) or uses_bundle:
            os.environ.setdefault("YOLO_CONFIG_DIR", str(settings.data_dir.resolve() / "ultralytics"))
            detector_config = json.loads(DETECTOR_CONFIG.read_text(encoding="utf-8"))
        if detector_config is not None:
            app.state.detector = LocalCrabDetector(detector_config)
            app.state.detector_confidence = detector_config["proposal_confidence"]
        if settings.experimental_classifier:
            from .classifier import ExperimentalClassifier
            from .crab_verifier import CrabVerifier
            app.state.inference = ExperimentalClassifier(
                settings.experimental_classifier, ids,
                detector_checkpoint=detector_checkpoint,
                detection_confidence=app.state.detector_confidence if detector_config else settings.crab_detection_confidence,
                detector=app.state.detector,
                verifier=(CrabVerifier(settings.experimental_crab_verifier, settings.crab_verifier_threshold)
                          if settings.experimental_crab_verifier else None),
            )
            # The bundled classifier owns detection and cropping in the same inference call.
            app.state.detector = None
        else:
            app.state.inference = Inference(settings.model_manifest, ids)
        if settings.app_env == "production":
            with sessions() as db:
                for identity in app.state.inference.info()["species_ids"]:
                    document = db.get(Species, identity).document
                    if document.get("identification_status") not in {"verified", "expert_reviewed"} or not document.get("last_reviewed") or not document.get("accepted_taxon_id"):
                        raise RuntimeError("Every released class requires reviewed knowledge and an accepted taxon identifier")
        app.state.sessions = sessions
        api_key = settings.gemini_api_key.get_secret_value().strip()
        if settings.app_env == 'development' and settings.live_pipeline_v2 and settings.live_gemini_enabled and api_key:
            from .gemini_assist import GeminiAssist
            live_pipeline.gemini = GeminiAssist(api_key, settings.gemini_model)
        try:
            yield
        finally:
            if live_pipeline.gemini is not None:
                live_pipeline.gemini.close()
            engine.dispose()

    app = FastAPI(title="Shellfie API", version="0.1.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None)
    app.state.live_pipeline = live_pipeline
    app.state.live_adapter_factory = LiveModelAdapter
    app.add_middleware(CORSMiddleware, allow_origins=settings.origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type", "X-CSRF-Token", "X-Admin-Key"])

    @app.middleware("http")
    async def headers(request: Request, call_next):
        request.state.request_id = str(uuid.uuid4())
        # Bound the entire streamed request, including chunked multipart bodies.
        received = 0
        receive = request._receive

        async def bounded_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > settings.max_upload_bytes + 65536:
                raise HTTPException(413, "Upload exceeds 10 MiB")
            return message

        request._receive = bounded_receive
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin and origin not in settings.origins:
                return JSONResponse({"error": {"code": "origin_denied", "message": "Origin not permitted"}, "request_id": request.state.request_id}, 403)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        return JSONResponse({"request_id": request.state.request_id, "error": {"code": str(exc.status_code), "message": exc.detail}}, exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"request_id": request.state.request_id, "error": {"code": "validation_error", "message": "Request validation failed", "fields": [{"path": list(e["loc"]), "message": e["msg"]} for e in exc.errors()]}}, 422)

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        return JSONResponse({"request_id": getattr(request.state, "request_id", None), "error": {"code": "internal_error", "message": "Processing failed. Please retry or contact support with the request ID."}}, 500)

    def rate(request: Request):
        check_rate(request, "photos", settings.rate_limit)

    def live_rate(request: Request):
        check_rate(request, "live", 240)

    def check_rate(request: Request, group: str, limit: int):
        # Do not trust caller-supplied X-Forwarded-For. Production ingress limits also required.
        key = (group, request.client.host if request.client else "unknown")
        now = time.monotonic()
        with limiter_lock:
            for stale in [k for k, q in limiter.items() if not q or q[-1] < now - 60]:
                del limiter[stale]
            queue = limiter[key]
            while queue and queue[0] < now - 60:
                queue.popleft()
            if len(queue) >= limit:
                raise HTTPException(429, "Too many requests; try again in a minute", headers={"Retry-After": "60"})
            queue.append(now)

    def owner(request: Request):
        token = request.cookies.get("crab_session", "")
        token_hash = digest(token)
        with sessions() as db:
            record = db.get(SessionRecord, token_hash)
            if not record or record.expires_at < time.time():
                raise HTTPException(401, "Start a session before continuing")
        if request.method not in {"GET", "HEAD"}:
            if not secrets.compare_digest(request.headers.get("x-csrf-token", ""), digest(token + ":csrf")):
                raise HTTPException(403, "Invalid CSRF token")
        return token_hash

    def admin(request: Request):
        if not settings.admin_api_key or not secrets.compare_digest(request.headers.get("x-admin-key", ""), settings.admin_api_key):
            raise HTTPException(403, "Reviewer access required")
        return "reviewer:" + digest(settings.admin_api_key)[:12]

    def owned(db, model, identity, user):
        item = db.get(model, identity)
        if item is None or item.owner != user:
            raise HTTPException(404, "Record not found")
        return item

    @app.get("/api/session", dependencies=[Depends(rate)])
    def session(request: Request, response: Response):
        token = request.cookies.get("crab_session", "")
        with sessions.begin() as db:
            record = db.get(SessionRecord, digest(token))
            if not record or record.expires_at < time.time():
                token = secrets.token_urlsafe(32)
                db.add(SessionRecord(token_hash=digest(token), expires_at=time.time() + 30 * 86400))
        response.set_cookie("crab_session", token, httponly=True, secure=settings.app_env == "production", samesite="lax", max_age=30 * 86400)
        return {"csrf_token": digest(token + ":csrf"), "history_retention_days": 30, "image_retention_hours": 24}

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/ready")
    def ready():
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ready", "inference_available": app.state.inference.info()["available"]}

    @app.get("/api/model")
    def model():
        info = app.state.inference.info()
        return {**info, "live_gemini_available": live_pipeline.gemini is not None,
                "crab_guard": {"configured": info["available"], "required": True,
                                       "policy": "local_crab_presence"}}

    @app.get("/api/species")
    def species():
        with sessions() as db:
            return {"items": [s.document for s in db.scalars(select(Species).order_by(Species.id))]}

    @app.get("/api/species/{species_id}")
    def species_detail(species_id: str):
        with sessions() as db:
            record = db.get(Species, species_id)
            if not record:
                raise HTTPException(404, "Species not found")
            return record.document

    async def read_photo(file: UploadFile, limit: int, limit_message: str):
        try:
            if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
                raise HTTPException(415, "Use JPEG, PNG, or WebP")
            content = await file.read(limit + 1)
        finally:
            await file.close()
        if len(content) > limit:
            raise HTTPException(413, limit_message)
        if not content:
            raise HTTPException(422, "Image is empty")
        return content

    @app.post("/api/uploads", status_code=201, dependencies=[Depends(rate)])
    async def upload(file: UploadFile = File(...), user: str = Depends(owner)):
        content = await read_photo(file, settings.max_upload_bytes, "Image exceeds 10 MiB")
        identity = str(uuid.uuid4())
        destination = uploads_dir / f"{identity}.jpg"
        try:
            await run_in_threadpool(scan, content, settings)
            details = await run_in_threadpool(sanitize, content, destination, settings)
            expiry = time.time() + 86400
            with sessions.begin() as db:
                db.add(Upload(id=identity, owner=user, object_key=destination.name, expires_at=expiry, **details))
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        return {"id": identity, **details, "expires_at": expiry, "training_consent": False}

    @app.get("/api/uploads/{upload_id}/image")
    def uploaded_image(upload_id: str, user: str = Depends(owner)):
        with sessions() as db:
            item = owned(db, Upload, upload_id, user)
            path = uploads_dir / item.object_key
            if item.expires_at < time.time() or not path.exists():
                raise HTTPException(410, "Image has expired")
        return FileResponse(path, media_type="image/jpeg")

    def inspect_photo(image, warnings, top_k):
        inference = app.state.inference
        detector = app.state.detector
        result = (predict_subjects(detector, image, app.state.detector_confidence,
                                   warnings, top_k, inference.predict)
                  if detector is not None else inference.predict(image, warnings, top_k))
        result["image_validation"] = {"policy_version": POLICY_VERSION, "passed": bool(result.get("subjects"))}
        return result

    def inspect_live_frame(content, user, stream_id):
        with BytesIO() as sanitized:
            scan(content, settings)
            details = sanitize(content, sanitized, settings)
            sanitized.seek(0)
            with Image.open(sanitized) as image:
                result = inspect_photo(image, details["warnings"], 1)
        has_independent_verifier = bool(settings.experimental_crab_verifier)
        with sessions() as db:
            subjects = []
            for subject in result.get("subjects", []):
                if subject["status"] == "identified" and subject["candidates"]:
                    identity = subject["candidates"][0]["species_id"]
                    species = db.get(Species, identity).document
                    subjects.append({"bounds": subject["bounds"], "species_id": identity,
                                     "name": species.get("english_name") or species["scientific_name"]})
                elif has_independent_verifier and subject.get("reason") == "ambiguous_species":
                    subjects.append({"bounds": subject["bounds"], "species_id": None, "name": None})
        subjects = live_trackers.update(user, stream_id, result.get("subjects", []), subjects)
        return {"subjects": subjects, "reason": result["reason"]}

    @app.post("/api/live-identification", dependencies=[Depends(live_rate)])
    async def live_identification(file: UploadFile = File(...), user: str = Depends(owner),
                                  stream_id: uuid.UUID = Form(default=uuid.UUID(int=0))):
        content = await read_photo(file, min(settings.max_upload_bytes, 1024 * 1024), "Camera frame exceeds 1 MiB")
        if not app.state.inference.info()["available"]:
            raise HTTPException(503, "Live identification is unavailable")
        if not inference_lock.acquire(blocking=False):
            raise HTTPException(503, "Inference is busy; retry shortly", headers={"Retry-After": "2"})
        try:
            return await run_in_threadpool(inspect_live_frame, content, user, str(stream_id))
        except CrabValidationUnavailable as error:
            raise HTTPException(503, "Live crab verification is temporarily unavailable") from error
        except ImportError as error:
            raise HTTPException(503, "Live tracking dependencies are missing; install the ML or training extras") from error
        finally:
            inference_lock.release()

    def inspect_live_frame_v2(content, user, stream_id, sequence, capture_ms, gemini_opt_in):
        start = time.monotonic()
        adapter = app.state.live_adapter_factory(app.state.inference, settings.live_classifier_device, settings.live_detector_device)
        with sessions() as db:
            names = {}
            for identity in adapter.metadata()['labels']:
                record = db.get(Species, identity)
                if record is None:
                    raise ValueError('Live classifier species is not registered')
                names[identity] = record.document.get('english_name') or record.document['scientific_name']
        with BytesIO() as sanitized:
            scan(content, settings)
            sanitize(content, sanitized, settings)
            sanitized.seek(0)
            with Image.open(sanitized) as image:
                image.load()
                decode_ms = (time.monotonic()-start)*1000
                return app.state.live_pipeline.process(user, stream_id, sequence, capture_ms,
                                                       image, adapter, names, decode_ms, gemini_opt_in)

    @app.post("/api/live-identification-v2", dependencies=[Depends(live_rate)])
    async def live_identification_v2(file: UploadFile = File(...), user: str = Depends(owner),
            stream_id: uuid.UUID = Form(...), sequence: int = Form(..., ge=0, le=2**53-1),
            capture_ms: float = Form(..., ge=0, allow_inf_nan=False),
            schema_version: Literal['shellfie.live.v2'] = Form(...), gemini_opt_in: bool = Form(False)):
        if not settings.live_pipeline_v2 or settings.app_env != 'development':
            raise HTTPException(503, 'Experimental live v2 is disabled')
        if stream_id.int == 0:
            raise HTTPException(422, 'A distinct camera stream UUID is required')
        content = await read_photo(file, min(settings.max_upload_bytes, 1024*1024), 'Camera frame exceeds 1 MiB')
        if not app.state.inference.info()['available']:
            raise HTTPException(503, 'Live identification is unavailable')
        if not inference_lock.acquire(blocking=False):
            raise HTTPException(503, 'Inference is busy; retry shortly', headers={'Retry-After': '2'})
        try:
            return await run_in_threadpool(inspect_live_frame_v2, content, user, str(stream_id), sequence,
                                           capture_ms, gemini_opt_in)
        except FrameOrderError as error:
            raise HTTPException(409, 'Duplicate or out-of-order camera frame') from error
        except LiveBusy as error:
            raise HTTPException(503, 'This camera already has a frame in progress', headers={'Retry-After': '1'}) from error
        except ImportError as error:
            raise HTTPException(503, 'Live tracking dependencies are unavailable') from error
        except (RuntimeError, ValueError, TypeError) as error:
            raise HTTPException(503, 'Live verification or classification is temporarily unavailable') from error
        finally:
            inference_lock.release()

    @app.post("/api/predictions", status_code=201, dependencies=[Depends(rate)])
    def predict(body: PredictRequest, request: Request, user: str = Depends(owner)):
        if not inference_lock.acquire(blocking=False):
            raise HTTPException(503, "Inference is busy; retry shortly", headers={"Retry-After": "2"})
        try:
            with sessions.begin() as db:
                upload_ids = list(dict.fromkeys([body.upload_id, *body.additional_upload_ids]))
                items = [owned(db, Upload, identity, user) for identity in upload_ids]
                for item in items:
                    if item.expires_at < time.time() or not (uploads_dir / item.object_key).exists():
                        raise HTTPException(410, "Image expired; upload it again")
                inference = app.state.inference
                model_info = inference.info()
                views = []
                seen = set()
                for item in items:
                    if item.sha256 in seen:
                        continue
                    seen.add(item.sha256)
                    path = uploads_dir / item.object_key
                    try:
                        result = inspect_photo(path, item.warnings, body.top_k)
                    except CrabValidationUnavailable:
                        result = {"status": "insufficient_information", "reason": "crab_validation_unavailable",
                                  "candidates": [], "ood": {"detected": None, "score": None, "method": "local_crab_detection"}}
                    views.append((item, validated_result(result)))
                item, result = combine_views(views) if len(views) > 1 else views[0]
                result = public_prediction(result)
                if len(upload_ids) > 1:
                    result["upload_ids"] = upload_ids
                    if result["candidates"]:
                        explanation = result.get("confidence_explanation", "")
                        result["confidence_explanation"] = (
                            "Scores are from the first usable view. Usable views must agree on the top species. "
                            + explanation
                        )
                candidates = result["candidates"] if not result.get("subjects") else [
                    candidate for subject in result["subjects"] for candidate in subject["candidates"]
                ]
                for candidate in candidates:
                    document = db.get(Species, candidate["species_id"]).document
                    candidate.update({"scientific_name": document["scientific_name"], "english_name": document["english_name"], "names": document["names"],
                                      "toxicity": document.get("toxicity", "unknown"),
                                      "knowledge_revision": document["revision"], "sources": document["sources"], "last_reviewed": document["last_reviewed"]})
                identity = str(uuid.uuid4())
                result.update({"id": identity, "request_id": request.state.request_id, "upload_id": item.id,
                               "model_version": model_info["version"], "created_at": time.time(),
                               "quality_warnings": item.warnings, "safety_disclaimer": SAFETY_WARNING,
                               "confidence_explanation": result.get("confidence_explanation", "Scores are calibrated relative to supported species, not the probability that a crab is safe or that all other species are excluded."),
                               "suggested_photos": ["dorsal", "side", "claw", "legs", "carapace", "ventral_if_safely_visible"],
                               "photo_guidance": "Photograph without touching or turning the animal. Juveniles and partial views may need expert examination."})
                db.add(Prediction(id=identity, owner=user, upload_id=item.id, result=result))
            return result
        finally:
            inference_lock.release()

    @app.get("/api/predictions")
    def history(limit: int = 20, offset: int = 0, user: str = Depends(owner)):
        if not 1 <= limit <= 100 or offset < 0:
            raise HTTPException(422, "Invalid pagination")
        with sessions() as db:
            records = db.scalars(select(Prediction).where(Prediction.owner == user, Prediction.created_at > time.time() - 30 * 86400).order_by(Prediction.created_at.desc()).limit(limit).offset(offset))
            required = active_verifier_model_version()
            return {"items": [public_prediction(r.result, required) for r in records], "limit": limit, "offset": offset}

    def active_verifier_model_version():
        inference = app.state.inference
        if settings.experimental_crab_verifier:
            return inference.info()["version"]
        return None

    @app.get("/api/predictions/{prediction_id}")
    def prediction(prediction_id: str, user: str = Depends(owner)):
        with sessions() as db:
            record = owned(db, Prediction, prediction_id, user)
            if record.created_at < time.time() - 30 * 86400:
                raise HTTPException(410, "Prediction expired")
            return public_prediction(record.result, active_verifier_model_version())

    @app.delete("/api/predictions/{prediction_id}", status_code=204)
    def delete_prediction(prediction_id: str, user: str = Depends(owner)):
        with sessions.begin() as db:
            record = owned(db, Prediction, prediction_id, user)
            for feedback in db.scalars(select(Feedback).where(Feedback.prediction_id == record.id)):
                db.delete(feedback)
            for identity in record.result.get("upload_ids", [record.upload_id]):
                item = db.get(Upload, identity)
                if item and item.owner == user:
                    (uploads_dir / item.object_key).unlink(missing_ok=True)
                    db.delete(item)
            db.delete(record)
        return Response(status_code=204)

    @app.post("/api/feedback", status_code=201, dependencies=[Depends(rate)])
    def feedback(body: FeedbackRequest, user: str = Depends(owner)):
        with sessions.begin() as db:
            owned(db, Prediction, body.prediction_id, user)
            if body.suggested_species_id and not db.get(Species, body.suggested_species_id):
                raise HTTPException(422, "Unknown species identifier")
            identity = str(uuid.uuid4())
            db.add(Feedback(id=identity, **body.model_dump()))
        return {"id": identity, "status": "pending", "training_eligible": False}

    @app.get("/api/admin/reviews")
    def reviews(actor: str = Depends(admin)):
        with sessions() as db:
            return {"items": [{"id": f.id, "prediction_id": f.prediction_id, "note": f.note, "suggested_species_id": f.suggested_species_id, "status": f.status} for f in db.scalars(select(Feedback).where(Feedback.status == "pending").limit(100))]}

    @app.post("/api/admin/reviews/{review_id}")
    def review(review_id: str, body: ReviewRequest, actor: str = Depends(admin), user: str = Depends(owner)):
        with sessions.begin() as db:
            item = db.get(Feedback, review_id)
            if not item:
                raise HTTPException(404, "Review not found")
            if item.status != "pending":
                raise HTTPException(409, "Review already resolved")
            item.status, item.review_note = body.decision, body.note
            db.add(Audit(id=str(uuid.uuid4()), actor=actor, action="feedback_review", target=review_id, details=body.model_dump()))
        return {"id": review_id, "status": body.decision, "training_eligible": False}

    @app.get("/api/admin/dataset")
    def dataset(actor: str = Depends(admin)):
        with sessions() as db:
            return {"items": [{"id": i.id, "status": i.status, **i.document} for i in db.scalars(select(DatasetItem).limit(100))]}

    @app.post("/api/admin/dataset", status_code=201)
    def add_dataset(body: DatasetSubmission, actor: str = Depends(admin), user: str = Depends(owner)):
        if ".." in body.object_key.split("/") or body.object_key.startswith("/"):
            raise HTTPException(422, "Object key must be relative")
        if not body.training_rights:
            raise HTTPException(422, "Training rights must be documented")
        identity = str(uuid.uuid4())
        with sessions.begin() as db:
            document = body.model_dump(mode="json")
            document["collected_at"] = time.time()
            db.add(DatasetItem(id=identity, document=document))
            db.add(Audit(id=str(uuid.uuid4()), actor=actor, action="dataset_import", target=identity, details={"provider": body.provider}))
        return {"id": identity, "status": "pending"}

    @app.post("/api/admin/dataset/{item_id}/review")
    def dataset_review(item_id: str, body: ReviewRequest, actor: str = Depends(admin), user: str = Depends(owner)):
        with sessions.begin() as db:
            item = db.get(DatasetItem, item_id)
            if not item:
                raise HTTPException(404, "Dataset item not found")
            if item.status != "pending":
                raise HTTPException(409, "Dataset review already resolved")
            item.status = body.decision
            item.document = {**item.document, "review_note": body.note, "reviewed_by": actor, "reviewed_at": time.time()}
            db.add(Audit(id=str(uuid.uuid4()), actor=actor, action="dataset_review", target=item_id, details=body.model_dump()))
        return {"id": item_id, "status": body.decision, "split": "unassigned"}

    return app


app = create_app()
