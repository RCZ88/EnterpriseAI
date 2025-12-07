import os
import chromadb
from chromadb.utils import embedding_functions
from openai import OpenAI # We use the OpenAI library to talk to OpenRouter

# --- CONFIGURATION ---
# 1. API SETUP: We are pointing the OpenAI client to OpenRouter
# REPLACE THIS WITH YOUR ACTUAL OPENROUTER KEY
OPENROUTER_API_KEY = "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"

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY
)

# --- PART 1: THE RETRIEVER (The Librarian) ---
# This is identical to your previous step.

print("--- 1. Initializing Vector Database ---")
# Setup Local Embedding Function (The "Translator" from Text -> Numbers)
local_ef = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name="all-MiniLM-L6-v2"
)

# Create/Connect to the Database
chroma_client = chromadb.Client()
collection = chroma_client.create_collection(
    name="company_knowledge_base",
    embedding_function=local_ef
)

# The "Textbook"
documents = [
    "The return policy allows returns within 30 days with a receipt. Items must be unworn.",
    "Support hours are Monday to Friday, 9 AM to 5 PM EST. We are closed on weekends.",
    "To reset your password, click 'Forgot Password' on the login page.",
    "Our premium plan costs $299/month and includes dedicated support."
]

# Indexing (Reading the book)
collection.add(
    documents=documents,
    ids=["doc1", "doc2", "doc3", "doc4"]
)
print("Knowledge Base Indexed.\n")

# --- PART 2: THE PROCESS ---

# User asks a question
user_query = "Can I call you on Saturday?"
print(f"USER ASKS: '{user_query}'")

# STEP A: RETRIEVAL (The Search)
print("Searching for relevant info...")
results = collection.query(
    query_texts=[user_query],
    n_results=1 # Fetch the SINGLE best paragraph
)

# Extract the raw text found
retrieved_context = results['documents'][0][0]
print(f"RETRIEVED CONTEXT: '{retrieved_context}'")


# --- PART 3: THE GENERATOR (The Speaker) ---

# STEP B: AUGMENTATION (The Injection)
# This is where we force the AI to read the "Textbook" before answering.
system_prompt = f"""
You are a helpful customer support agent. 
Answer the user's question using ONLY the context provided below.
If the answer is not in the context, say "I don't have that information."

CONTEXT INFORMATION:
{retrieved_context}
"""

print("\n--- 3. Generating Answer via OpenRouter ---")
completion = client.chat.completions.create(
    # We use a free model on OpenRouter for testing
    model="tngtech/tng-r1t-chimera:free",
    messages=[
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_query}
    ]
)

# STEP C: GENERATION (The Output)
ai_response = completion.choices[0].message.content
print(f"\nFINAL AI RESPONSE:\n{ai_response}")