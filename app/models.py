from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

WorkspaceMode = Literal["personal", "team"]
SourceKind = Literal["journal", "calendar", "expense", "project", "retro", "activity", "other"]
InsightCategory = Literal["pattern", "turning_point", "blind_spot", "thin_evidence"]
ConfidenceLevel = Literal["strong", "moderate", "thin"]


class SourceFile(BaseModel):
    id: str
    name: str
    kind: SourceKind
    format: str  # csv, ics, md, txt, json, pdf, docx, paste
    uploaded_at: str
    entry_count: int = 0
    is_private: bool = False
    summary: str = ""
    raw_preview: str = ""


class YearEntry(BaseModel):
    id: str
    source_id: str
    source_name: str
    kind: SourceKind
    date: Optional[str] = None  # YYYY-MM-DD when known
    month: Optional[int] = None  # 1..12
    title: str
    text: str
    amount: Optional[float] = None
    duration_hours: Optional[float] = None
    energy_score: Optional[float] = None  # -2 (drained) to +2 (energized), or None
    sentiment_score: Optional[float] = None  # -1 to +1
    tags: list[str] = Field(default_factory=list)
    category: Optional[str] = None
    row_ref: Optional[str] = None  # e.g., "row #14" or "line 22"
    is_private: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class Citation(BaseModel):
    entry_id: str
    label: str  # e.g. "Journal · Mar 14"
    source_name: str
    date: Optional[str] = None
    excerpt: str
    row_ref: Optional[str] = None
    is_private: bool = False


class InsightRevision(BaseModel):
    id: str
    timestamp: str
    previous_title: str
    previous_summary: str
    previous_confidence: ConfidenceLevel
    user_challenge: str
    challenge_type: str
    engine_response: str
    new_title: str
    new_summary: str
    new_confidence: ConfidenceLevel


class Insight(BaseModel):
    id: str
    category: InsightCategory
    title: str
    summary: str
    detail: str
    confidence: ConfidenceLevel
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_reason: str
    evidence_gap_note: Optional[str] = None  # Plain admission when evidence is thin/missing
    months: list[int] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    is_private: bool = False  # Excluded from shareable story if True
    exclude_from_story: bool = False
    revisions: list[InsightRevision] = Field(default_factory=list)
    reshaped: bool = False
    tags: list[str] = Field(default_factory=list)


class MonthSummary(BaseModel):
    month: int
    label: str
    entry_count: int = 0
    journal_count: int = 0
    calendar_count: int = 0
    expense_count: int = 0
    project_count: int = 0
    retro_count: int = 0
    other_count: int = 0
    avg_energy: Optional[float] = None
    avg_sentiment: Optional[float] = None
    meeting_hours: float = 0.0
    total_spend: float = 0.0
    drain_score: float = 0.0  # 0..100 normalized estimate
    coverage_level: ConfidenceLevel = "thin"
    key_theme: str = ""
    has_gap: bool = False


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    timestamp: str
    citations: list[Citation] = Field(default_factory=list)
    confidence: Optional[ConfidenceLevel] = None
    evidence_note: Optional[str] = None
    follow_ups: list[str] = Field(default_factory=list)
    engine_label: Optional[str] = None
    challenged: bool = False
    challenge_note: Optional[str] = None


class PlanItem(BaseModel):
    id: str
    bucket: Literal["keep", "stop", "start"]
    title: str
    rationale: str
    guardrail: str
    metric: str
    quarter: Optional[str] = None  # Q1..Q4 or Ongoing
    effort: Literal["low", "medium", "high"] = "medium"
    linked_insight_ids: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    done: bool = False


class QuarterMilestone(BaseModel):
    quarter: Literal["Q1", "Q2", "Q3", "Q4"]
    theme: str
    focus: str
    checkpoint: str
    capacity_note: str
    linked_actions: list[str] = Field(default_factory=list)


class YearPlan(BaseModel):
    year: int = 2027
    ambition: Literal["gentle", "steady", "stretch"] = "steady"
    weekly_hours: int = 8
    constraint_note: str = ""
    headline: str = ""
    reality_audit: str = ""
    overcommit_warning: Optional[str] = None
    generated_at: str = ""
    engine_label: str = ""
    items: list[PlanItem] = Field(default_factory=list)
    quarters: list[QuarterMilestone] = Field(default_factory=list)


class PrivacyConfig(BaseModel):
    redaction_terms: list[str] = Field(default_factory=list)
    auto_redact_emails: bool = True
    auto_redact_currency: bool = False
    hide_blind_spots_in_story: bool = False
    hide_thin_evidence_in_story: bool = False
    hide_raw_quotes_in_story: bool = False


class StorySlide(BaseModel):
    id: str
    type: Literal["cover", "numbers", "arc", "turning_points", "patterns", "lessons", "plan", "closing"]
    eyebrow: str
    title: str
    body: str
    bullets: list[str] = Field(default_factory=list)
    stats: list[dict[str, str]] = Field(default_factory=list)
    quotes: list[dict[str, str]] = Field(default_factory=list)


class PrivacyAuditReport(BaseModel):
    verified_clean: bool = True
    excluded_files_count: int = 0
    excluded_entries_count: int = 0
    excluded_insights_count: int = 0
    redacted_occurrences_count: int = 0
    redacted_terms_hit: list[str] = Field(default_factory=list)
    excluded_reasons: list[str] = Field(default_factory=list)
    residual_leaks: list[str] = Field(default_factory=list)


class YearStory(BaseModel):
    id: str
    title: str
    subtitle: str
    author_label: str
    mode: WorkspaceMode
    year: int = 2026
    tone: Literal["warm", "minimal", "retro", "playful"] = "warm"
    audience: Literal["friends", "public", "team", "keepsake"] = "public"
    created_at: str
    engine_label: str = ""
    summary_markdown: str = ""
    slides: list[StorySlide] = Field(default_factory=list)
    monthly_arc: list[dict[str, Any]] = Field(default_factory=list)
    privacy_audit: PrivacyAuditReport = Field(default_factory=PrivacyAuditReport)


class AnalysisOverview(BaseModel):
    headline: str
    honest_summary: str
    biggest_strength: str
    hardest_truth: str
    data_completeness_pct: int
    strong_months: int
    thin_months: int
    missing_sources_hint: str
    total_entries: int
    public_entries: int
    private_entries: int
    total_spend: float
    total_meeting_hours: float
    avg_energy: Optional[float] = None
    draining_months: list[str] = Field(default_factory=list)
    energizing_months: list[str] = Field(default_factory=list)
    last_analyzed_at: str = ""
    engine_label: str = "Local Analytical Engine"
    engine_mode: Literal["live_genai", "local"] = "local"


class WorkspaceState(BaseModel):
    mode: WorkspaceMode = "personal"
    year: int = 2026
    owner_name: str = "Maya Chen"
    stated_goals: list[str] = Field(default_factory=list)
    sources: list[SourceFile] = Field(default_factory=list)
    entries: list[YearEntry] = Field(default_factory=list)
    months: list[MonthSummary] = Field(default_factory=list)
    overview: Optional[AnalysisOverview] = None
    insights: list[Insight] = Field(default_factory=list)
    chat: list[ChatMessage] = Field(default_factory=list)
    plan: Optional[YearPlan] = None
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)
    story: Optional[YearStory] = None


class EngineConfigRequest(BaseModel):
    provider: Literal["local", "gemini", "openai", "custom"] = "local"
    api_key: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
