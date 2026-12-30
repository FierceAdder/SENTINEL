"""
SENTINEL - FastAPI Real-Time Routing Server & WebSocket Gateway
Provides REST and WebSocket endpoints for real-time notification routing,
decision streaming, digest management, analytics, and preference configuration.
"""

import logging
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Ensure code directory is in sys.path
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import config
from calibrator import SelfCalibrator
from confidence import ConfidenceCalibrator
from context_builder import ContextBuilder
from feedback import FeedbackEngine
from guardrails import GuardrailsEngine
from introspector import DecisionIntrospector
from knowledge_builder import KnowledgeStore
from media_processor import MediaProcessor
from models import RoutingDecision
from providers import get_provider, get_provider_stats
from router import RouterEngine
from store import StorageEngine, get_store

logger = logging.getLogger("SENTINEL.server")

# ── Pipeline State Container ───────────────────────────────────────────────────
class PipelineState:
    def __init__(self):
        self._initialized = False
        self.store = None
        self.media_processor = None
        self.guardrails = None
        self.context_builder = None
        self.provider = None
        self.router = None
        self.introspector = None
        self.calibrator = None
        self.db = None
        self.feedback_engine = None
        self.start_time = time.time()

    def ensure_initialized(self):
        if self._initialized:
            return
        logger.info("Initializing SENTINEL Pipeline components...")
        self.start_time = time.time()
        self.db = get_store()
        self.store = KnowledgeStore()
        self.media_processor = MediaProcessor()
        self.guardrails = GuardrailsEngine(valid_historical_message_ids=self.store.valid_evidence_ids)
        self.context_builder = ContextBuilder(self.store, self.media_processor)
        self.provider = get_provider()
        self.router = RouterEngine(self.provider, self.guardrails)
        self.introspector = DecisionIntrospector()
        self.calibrator = ConfidenceCalibrator()
        self.feedback_engine = FeedbackEngine(self.db, self.guardrails, self.router)

        if config.ENABLE_SELF_CALIBRATION and config.SAMPLE_MESSAGES_CSV.exists():
            try:
                sample_calibrator = SelfCalibrator()
                _, meta_rules = sample_calibrator.calibrate([])
                self.router.set_meta_rules(meta_rules)
                logger.info(f"Loaded {len(meta_rules)} initial meta-rules into RouterEngine.")
            except Exception as e:
                logger.warning(f"Could not load pre-calibration rules: {e}")

        self._initialized = True
        logger.info("SENTINEL Pipeline components successfully initialized.")



state = PipelineState()


# ── WebSocket Connection Manager ───────────────────────────────────────────────
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        logger.info(f"WebSocket client connected. Active: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(f"WebSocket client disconnected. Active: {len(self.active_connections)}")

    async def broadcast(self, message: dict):
        disconnected = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                disconnected.append(connection)
        for dead in disconnected:
            self.disconnect(dead)


ws_manager = ConnectionManager()


# ── Lifespan Startup / Shutdown ────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting SENTINEL AI Real-Time Notification Server...")
    state.ensure_initialized()
    logger.info("SENTINEL Server ready to route incoming notifications in real-time.")
    yield
    logger.info("Shutting down SENTINEL Server.")



# ── FastAPI App Setup ─────────────────────────────────────────────────────────
app = FastAPI(
    title="SENTINEL Notification Router API",
    description="Privacy-first, real-time AI Notification Routing & Scam Interception Engine",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Pydantic Request & Response Schemas ────────────────────────────────────────
class SingleRouteRequest(BaseModel):
    message_id: Optional[str] = Field(default=None, description="Unique message identifier")
    user_id: Optional[str] = Field(default="user_primary", description="Receiving user ID")
    sender_id: Optional[str] = Field(default="", description="Sender ID / phone / business ID")
    sender_name: Optional[str] = Field(default="", description="Sender contact display name")
    conversation_type: Optional[str] = Field(
        default="personal", description="Type: personal | group | business"
    )
    group_id: Optional[str] = Field(default="", description="Group ID if conversation_type=group")
    business_id: Optional[str] = Field(default="", description="Business ID if conversation_type=business")
    message_text: str = Field(description="Raw message text content")
    media_type: Optional[str] = Field(default="", description="Optional media: image | voice")
    media_id: Optional[str] = Field(default="", description="Optional media identifier in dataset/media")
    forwarded_count: Optional[int] = Field(default=0, description="Forwarded message hop count")
    app_source: Optional[str] = Field(
        default="whatsapp", description="Source app: whatsapp | telegram | sms | gmail | other"
    )


class BatchRouteRequest(BaseModel):
    messages: List[SingleRouteRequest]


class PreferencesModel(BaseModel):
    user_id: Optional[str] = "user_primary"
    dnd_enabled: bool = False
    dnd_start: str = "22:00"
    dnd_end: str = "07:00"
    priority_contacts: List[str] = Field(default_factory=list)
    muted_senders: List[str] = Field(default_factory=list)
    sensitivity: str = "standard"
    digest_schedule: str = "3x_daily"


class FeedbackModel(BaseModel):
    message_id: str
    original_action: str
    corrected_action: str
    original_type: Optional[str] = ""
    corrected_type: Optional[str] = ""
    user_comment: Optional[str] = ""


# ── Helper Routing Function ───────────────────────────────────────────────────
def _route_single_internal(req: SingleRouteRequest) -> Dict[str, Any]:
    state.ensure_initialized()
    start_t = time.perf_counter()
    msg_id = req.message_id or f"msg_{int(datetime.now().timestamp()*1000)}"
    user_id = req.user_id or "user_primary"

    # Check User Preference Overrides First
    prefs = state.db.get_preferences(user_id)

    sender = req.sender_id or req.sender_name

    # Check if sender is in user's muted list
    if sender and sender in prefs.get("muted_senders", []):
        latency_ms = round((time.perf_counter() - start_t) * 1000, 2)
        decision_dict = {
            "message_id": msg_id,
            "user_id": user_id,
            "sender_id": req.sender_id,
            "sender_name": req.sender_name,
            "conversation_type": req.conversation_type,
            "raw_text": req.message_text,
            "sanitized_text": req.message_text,
            "media_type": req.media_type,
            "action": "mute",
            "message_type": "spam",
            "reason": f"Sender '{sender}' is on your custom muted senders list.",
            "confidence": 0.95,
            "evidence_message_ids": "none",
            "guardrail_layer": "USER_PREFERENCE_MUTE",
            "latency_ms": latency_ms,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        state.db.save_decision(decision_dict)
        return decision_dict

    # ── DND enforcement ─────────────────────────────────────────────────────────
    # Priority contacts still break through DND (scams never do)
    is_priority = sender and sender in prefs.get("priority_contacts", [])

    def _in_dnd_window(prefs: dict) -> bool:
        """Returns True if current local time is within DND start→end window."""
        if not prefs.get("dnd_enabled"):
            return False
        try:
            now = datetime.now()
            start_h, start_m = map(int, prefs.get("dnd_start", "22:00").split(":"))
            end_h, end_m = map(int, prefs.get("dnd_end", "07:00").split(":"))
            dnd_start_min = start_h * 60 + start_m
            dnd_end_min = end_h * 60 + end_m
            now_min = now.hour * 60 + now.minute
            if dnd_start_min > dnd_end_min:  # Crosses midnight (e.g. 22:00 → 07:00)
                return now_min >= dnd_start_min or now_min < dnd_end_min
            return dnd_start_min <= now_min < dnd_end_min
        except Exception:
            return False

    in_dnd = _in_dnd_window(prefs)
    sensitivity = prefs.get("sensitivity", "standard")

    # Format into standard dict for context builder
    msg_dict = {
        "message_id": msg_id,
        "user_id": user_id,
        "conversation_type": req.conversation_type or "personal",
        "group_id": req.group_id or "",
        "business_id": req.business_id or "",
        "sender_user_id": req.sender_id or "",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "message_text": req.message_text,
        "media_type": req.media_type or "",
        "media_id": req.media_id or "",
        "forwarded_count": req.forwarded_count or 0,
    }

    # 1. Build Context & Sanitize via PRISM
    context_packet = state.context_builder.build_context(msg_dict)
    prompt_str = state.context_builder.format_prompt(context_packet)
    sanitized_text = context_packet.get("sanitized_text", req.message_text)
    lang = context_packet.get("language", "en")

    # 2. Route via Router Engine (L1/L2 ML Guardrails + LLM)
    raw_decision: RoutingDecision = state.router.route_message(
        msg_dict, prompt_str, language=lang
    )

    # 3. Single-item Introspection & Confidence Clamping
    introspected = state.introspector.introspect([raw_decision])
    calibrated = state.calibrator.calibrate_decisions(introspected)[0]

    # Priority contact override: VIP senders always notify (never for scam)
    guardrail_override = ""
    if is_priority and calibrated.message_type != "scam":
        if calibrated.action != "notify":
            calibrated.action = "notify"
        if "[Priority Contact]" not in calibrated.reason:
            calibrated.reason = f"[Priority Contact] {calibrated.reason}"
        calibrated.confidence = max(calibrated.confidence, 0.90)
        guardrail_override = "VIP_PRIORITY_CONTACT"

    # DND enforcement: during quiet hours, notify → digest for non-priority senders
    # Scam/injection decisions are NEVER downgraded by DND — safety overrides sleep
    elif in_dnd and not is_priority and calibrated.action == "notify" and calibrated.message_type not in ("scam", "urgent"):
        calibrated.action = "digest"
        calibrated.reason = f"[DND] {calibrated.reason}"
        calibrated.confidence = max(calibrated.confidence, 0.80)
        guardrail_override = "DND_SCHEDULE"

    # Strict sensitivity: outside quiet hours too, only urgent messages and priority contacts interrupt
    elif sensitivity == "strict" and calibrated.action == "notify" and calibrated.message_type not in ("scam", "urgent"):
        calibrated.action = "digest"
        calibrated.reason = f"[Strict] {calibrated.reason}"
        calibrated.confidence = max(calibrated.confidence, 0.80)
        guardrail_override = "SENSITIVITY_STRICT"

    # Relaxed sensitivity: personal conversation notifies instead of waiting, except in quiet hours
    elif sensitivity == "relaxed" and not in_dnd and calibrated.action == "digest" and calibrated.message_type == "personal":
        calibrated.action = "notify"
        calibrated.reason = f"[Relaxed] {calibrated.reason}"
        calibrated.confidence = max(calibrated.confidence, 0.80)
        guardrail_override = "SENSITIVITY_RELAXED"

    latency_ms = round((time.perf_counter() - start_t) * 1000, 2)

    # Extract guardrail layer if triggered — keyed by msg_id, not [-1], to be concurrency-safe
    guardrail_layer = ""
    for journal_entry in reversed(state.router.decision_journal):
        if journal_entry.get("message_id") == msg_id:
            guardrail_layer = journal_entry.get("guardrail_layer", "")
            break

    decision_dict = {
        "message_id": calibrated.message_id,
        "user_id": user_id,
        "sender_id": req.sender_id,
        "sender_name": req.sender_name,
        "conversation_type": req.conversation_type,
        "raw_text": req.message_text,
        "sanitized_text": sanitized_text,
        "media_type": req.media_type,
        "action": calibrated.action,
        "message_type": calibrated.message_type,
        "reason": calibrated.reason,
        "confidence": calibrated.confidence,
        "evidence_message_ids": calibrated.evidence_message_ids,
        "guardrail_layer": guardrail_override or guardrail_layer,
        "latency_ms": latency_ms,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    # Save to SQLite
    state.db.save_decision(decision_dict)
    return decision_dict


# ── API Endpoints ─────────────────────────────────────────────────────────────

@app.post("/api/route", summary="Route a single incoming notification in real-time")
async def route_single(req: SingleRouteRequest):
    """
    Accepts an incoming notification message payload, runs PRISM privacy redaction,
    hybrid ML guardrails, and LLM reasoning, returning a structured routing action.
    """
    try:
        decision = _route_single_internal(req)
        # Broadcast to any active WebSocket listeners (e.g. Dashboard)
        await ws_manager.broadcast({"event": "new_decision", "data": decision})
        return decision
    except Exception as e:
        logger.exception(f"Error routing message: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/route/batch", summary="Route multiple messages with cross-batch introspection")
async def route_batch(req: BatchRouteRequest):
    """
    Routes a batch of incoming messages, executes full introspection across the batch,
    and returns all decision records.
    """
    results = []
    errors = []
    for msg in req.messages:
        try:
            dec = _route_single_internal(msg)
            results.append(dec)
            await ws_manager.broadcast({"event": "new_decision", "data": dec})
        except Exception as e:
            logger.exception(f"Error routing batch item {msg.message_id}: {e}")
            errors.append({"message_id": msg.message_id, "error": str(e)})

    return {"total": len(results), "errors": errors, "decisions": results}


@app.get("/api/history", summary="Get paginated history of routed notifications")
def get_history(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    action: Optional[str] = Query(None, description="Filter: notify | digest | mute | all"),
    search: Optional[str] = Query(None, description="Search keyword in text or reason"),
):
    state.ensure_initialized()
    items, total = state.db.get_history(limit=limit, offset=offset, action=action, search=search)
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@app.get("/api/digest", summary="Get unread batched digest items")
def get_digest(
    user_id: str = Query("user_primary"),
    unread_only: bool = Query(True),
):
    state.ensure_initialized()
    items = state.db.get_digest(user_id=user_id, unread_only=unread_only)
    return {"user_id": user_id, "count": len(items), "items": items}


@app.post("/api/digest/read", summary="Mark digest messages as read/cleared")
def mark_digest_read(
    message_ids: Optional[List[str]] = None,
    user_id: str = "user_primary",
):
    state.ensure_initialized()
    state.db.mark_digest_read(message_ids=message_ids, user_id=user_id)
    return {"status": "success", "message": "Digest items marked as read."}


@app.get("/api/stats", summary="Get real-time routing metrics, accuracy, and guardrail breakdown")
def get_stats():
    state.ensure_initialized()
    db_stats = state.db.get_stats()
    provider_stats = get_provider_stats()
    uptime_sec = round(time.time() - state.start_time, 1) if hasattr(state, "start_time") else 0

    return {
        "uptime_seconds": uptime_sec,
        "database_stats": db_stats,
        "provider_stats": provider_stats,
        "config": {
            "llm_provider": config.PROVIDER,
            "llm_model": config.MODEL_NAME,
            "prism_enabled": config.PRISM_ENABLED,
            "local_ocr_enabled": config.LOCAL_OCR_ENABLED,
            "local_asr_enabled": config.LOCAL_ASR_ENABLED,
            "headroom_enabled": config.HEADROOM_ENABLED,
        },
    }


@app.get("/api/preferences", summary="Get user notification preferences")
def get_preferences(user_id: str = Query("user_primary")):
    state.ensure_initialized()
    return state.db.get_preferences(user_id)


@app.put("/api/preferences", summary="Update user notification preferences")
def update_preferences(prefs: PreferencesModel):
    state.ensure_initialized()
    saved = state.db.save_preferences(prefs.user_id or "user_primary", prefs.model_dump())
    return {"status": "success", "preferences": saved}


@app.post("/api/feedback", summary="Submit a user correction for active reinforcement & retraining")
async def submit_feedback(fb: FeedbackModel):
    state.ensure_initialized()
    result = state.feedback_engine.process_feedback(fb.model_dump())
    await ws_manager.broadcast({"event": "feedback_received", "data": result})
    return result



@app.get("/api/health", summary="Health check & component availability")
def health_check():
    state.ensure_initialized()
    import pytesseract


    tesseract_ok = False
    try:
        pytesseract.get_tesseract_version()
        tesseract_ok = True
    except Exception:
        tesseract_ok = False

    whisper_ok = state.media_processor.whisper_model is not None if hasattr(state, "media_processor") else False

    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "components": {
            "sqlite_store": True,
            "tesseract_ocr": tesseract_ok,
            "whisper_asr": whisper_ok,
            "ml_guardrail": state.guardrails.ml_classifier.model is not None if hasattr(state, "guardrails") else False,
            "llm_provider": state.provider.__class__.__name__ if hasattr(state, "provider") else "None",
        },
    }


# ── WebSocket Feed ─────────────────────────────────────────────────────────────
@app.websocket("/ws/feed")
async def websocket_feed(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            # Keep connection open and accept ping messages
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


# ── Serve Static Files for Dashboard UI ───────────────────────────────────────
STATIC_DIR = CODE_DIR / "static"
if STATIC_DIR.exists():
    @app.middleware("http")
    async def revalidate_pages(request, call_next):
        # Without this, browsers may keep showing old CSS/JS after an update
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def serve_landing():
        return FileResponse(str(STATIC_DIR / "landing.html"))

    @app.get("/how-it-works", include_in_schema=False)
    async def serve_walkthrough():
        return FileResponse(str(STATIC_DIR / "pipeline.html"))

    @app.get("/dashboard", include_in_schema=False)
    async def serve_dashboard():
        return FileResponse(str(STATIC_DIR / "index.html"))
