from pydantic import BaseModel, Field, model_validator
from typing import Optional

class GenerateQuestionsRequest(BaseModel):
    job_role: str = Field(..., min_length=1, max_length=200)
    job_description: str = Field(..., min_length=1, max_length=10000)
    resume_text: Optional[str] = Field(None, max_length=5000)
    mode: str = Field("practice", max_length=20)
    num_technical: int = Field(4, ge=0, le=10)
    num_behavioral: int = Field(3, ge=0, le=10)
    num_scenario: int = Field(3, ge=0, le=10)

    @model_validator(mode="after")
    def at_least_one_question(self):
        if self.num_technical + self.num_behavioral + self.num_scenario < 1:
            raise ValueError("At least one question must be requested")
        return self

class EvaluateAnswerRequest(BaseModel):
    session_id: str
    question_id: str
    question_text: str = Field(..., max_length=2000)
    question_category: str
    question_difficulty: str
    answer_text: str = Field(..., max_length=5000)
    job_role: str = Field(..., max_length=200)