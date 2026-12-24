from pydantic import BaseModel
from typing import List, Dict, Any, Optional


class CategoryScore(BaseModel):
    technical_knowledge: Optional[float] = None
    communication: Optional[float] = None


class Report(BaseModel):
    session_id: str
    user_id: Optional[str] = None
    job_role: str = ""
    mode: str = "practice"
    overall_score: Optional[float] = None
    category_scores: CategoryScore
    weak_areas: List[str] = []
    recommended_topics: List[str] = []
    suggested_improvements: List[str] = []
    communication_improvement: List[str] = []
    brutal_assessment: str = ""
    overall_sentiment: str = ""
    overall_intent: str = ""
    question_breakdown: List[Dict[str, Any]] = []
    mlim_summary: Dict[str, Any] = {}
    integrity_summary: Dict[str, Any] = {}
    total_questions: int = 0
    completed_questions: int = 0
    scored_questions: int = 0
    skipped_questions: int = 0
    not_scored_questions: int = 0
    hiring_recommendation: Optional[str] = None
