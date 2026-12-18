import os
from openai import OpenAI

client = OpenAI(
    base_url="https://router.huggingface.co/v1",
    api_key=os.environ["HF_TOKEN"],
    timeout=90.0,
    max_retries=1,
)

model = os.environ["HF_MODEL"]

response = client.chat.completions.create(
    model=model,
    messages=[
        {
            "role": "user",
            "content": "Reply with only the word READY."
        }
    ],
    max_tokens=50,
    temperature=0
)

print("Model:", response.model)
print("Response:", response.choices[0].message.content)