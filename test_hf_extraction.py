import os
import json
from openai import OpenAI
from pydantic import BaseModel, ConfigDict
from typing import Literal


class Relationship(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str
    predicate: Literal[
        "PARENT_OF",
        "CHILD_OF",
        "DISCIPLE_OF",
        "TEACHER_OF",
        "INSTRUCTS",
        "DEVOTEE_OF"
    ]
    object: str
    evidence: str


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relationships: list[Relationship]


client = OpenAI(
    base_url="https://router.huggingface.co/v1",
    api_key=os.environ["HF_TOKEN"],
    timeout=90.0,
    max_retries=1
)

# Synthetic test text, not an imported scripture passage.
passage = "Abhimanyu was the son of Arjuna."

response = client.chat.completions.create(
    model=os.environ["HF_MODEL"],
    messages=[
        {
            "role": "system",
            "content": (
                "You are a knowledge graph extraction engine. "
                "Extract only explicitly supported relationships. "
                "Discover unknown entities when necessary. "
                "Do not substitute nearby known entities. "
                "Do not extract negated or hypothetical "
                "relationships as positive facts. "
                "Evidence must be copied exactly from the input. "
                "Return an empty relationship list if uncertain."
            )
        },
        {
            "role": "user",
            "content": passage
        }
    ],
    response_format={
        "type": "json_schema",
        "json_schema": {
            "name": "knowledge_graph_extraction",
            "strict": True,
            "schema": ExtractionResult.model_json_schema()
        }
    },
    temperature=0,
    max_tokens=500
)

result = ExtractionResult.model_validate_json(
    response.choices[0].message.content
)

for relationship in result.relationships:
    if relationship.evidence not in passage:
        raise ValueError("Invalid source evidence")

print(json.dumps(
    result.model_dump(),
    ensure_ascii=False,
    indent=2
))