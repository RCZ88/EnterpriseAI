import os
import chromadb
from chromadb.utils import embedding_functions
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
import shutil
from pydantic import BaseModel
from openai import OpenAI
from pypdf import PdfReader
import io
import uuid
import database
from dotenv import load_dotenv
import sqlite3




# 1. SETUP: The "Restaurant" (API App)
app = FastAPI()
MEMORY_BANK = {}
CONTEXT_SPAN = 10
company_name = "VALVE"

# --- ADD THIS BLOCK ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # WARNING: In production, specific domains only! For now, allow everyone.
    allow_credentials=True,
    allow_methods=["*"], # Allow GET, POST, OPTIONS, etc.
    allow_headers=["*"], # Allow all headers
)
# ----------------------

load_dotenv()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

if not OPENROUTER_API_KEY:
    raise ValueError("OPENROUTER_API_KEY environment variable not set")

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY
)

# 3. INITIALIZE DB (The Kitchen)
# We do this once when the server starts, not for every request.
print("--- Booting up RAG Engine ---")
local_ef = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name="all-MiniLM-L6-v2"
)
chroma_client = chromadb.PersistentClient(path="./chroma_db")

# --- SMART LOADING ---
# Only add the default documents if the collection is empty.
# if collection.count() == 0:
#     print("--- Collection empty. Loading default documents... ---")
#     documents = [
#         "The return policy allows returns within 30 days with a receipt. Items must be unworn.",
#         "Support hours are Monday to Friday, 9 AM to 5 PM EST. We are closed on weekends.",
#         "To reset your password, click 'Forgot Password' on the login page.",
#         "Our premium plan costs $299/month and includes dedicated support."
#     ]
#     collection.add(
#         documents=documents,
#         ids=["doc1", "doc2", "doc3", "doc4"]
#     )
# else:
#     print(f"--- Loaded existing database with {collection.count()} documents ---")

print("--- Engine Ready ---")


# 4. DEFINE THE INPUT (The Order Ticket)
# Pydantic ensures the user sends the right data format.
class QueryRequest(BaseModel):
    question: str
    session_id:str
    company_id:str
    model:str = "amazon/nova-2-lite-v1:free"

class LoginRequest(BaseModel):
    name: str
    password: str

# We need Pydantic models for the new requests
class ModelUpdateRequest(BaseModel):
    company_id: str
    model: str

class DeleteFileRequest(BaseModel):
    company_id: str
    filename: str

@app.post("/register")
async def register_company(creds: LoginRequest):
    company_id = database.create_company(creds.name, creds.password)
    if not company_id:
        raise HTTPException(status_code=400, detail="Company name already exists")

    # Create a physical folder for this company
    os.makedirs(f"storage/{company_id}", exist_ok=True)

    return {"status": "success", "company_id": company_id, "message": "Company registered!"}


@app.post("/login")
async def login_company(creds: LoginRequest):
    company = database.get_company(creds.name, creds.password)
    if not company:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    return {
        "status": "success",
        "company_id": company[0],
        "name": company[1],
        "model": company[2]
    }

# A simple check to see if the server is alive
@app.get("/")
async def root():
    return {"message": "Enterprise AI Server is Online!"}


@app.get("/files/{company_id}")
async def list_company_files(company_id: str):
    # Connect to the SQLite DB directly to get the list
    conn = sqlite3.connect("saas_platform.db")
    cursor = conn.cursor()

    cursor.execute("SELECT filename, upload_date FROM files WHERE company_id=?", (company_id,))
    files = cursor.fetchall()
    conn.close()

    # Convert to JSON format
    file_list = [{"filename": f[0], "date": f[1]} for f in files]
    return {"status": "success", "files": file_list}

# 5. THE ENDPOINT (The Waiter)
# This is what the outside world talks to.


# --- ADMIN SETTINGS ENDPOINTS ---

@app.post("/update_model")
async def update_model_endpoint(request: ModelUpdateRequest):
    database.update_company_model(request.company_id, request.model)
    return {"status": "success", "message": f"Model updated to {request.model}"}

@app.delete("/delete_file")
async def delete_file_endpoint(request: DeleteFileRequest):
    # 1. DELETE FROM CHROMA (The Brain)
    # We remove any chunks that belong to this company AND this filename
    try:
        collection = chroma_client.get_collection("saas_knowledge_base")
        collection.delete(
            where={
                "$and": [
                    {"company_id": request.company_id},
                    {"filename": request.filename}
                ]
            }
        )
    except Exception as e:
        print(f"Chroma delete error (might be empty): {e}")

    # 2. DELETE FROM STORAGE (The File System)
    file_path = f"storage/{request.company_id}/{request.filename}"
    if os.path.exists(file_path):
        os.remove(file_path)

    # 3. DELETE FROM SQL (The Record)
    database.delete_file_record(request.company_id, request.filename)

    return {"status": "success", "message": "File deleted from Brain and Disk."}

@app.post("/chat")
async def chat_endpoint(request: QueryRequest):
    user_query = request.question
    session_id = request.session_id

    # 1. MEMORY
    if session_id not in MEMORY_BANK:
        MEMORY_BANK[session_id] = []
    past_history = MEMORY_BANK[session_id]

    # 2. RAG SEARCH

    collection = chroma_client.get_or_create_collection(name="saas_knowledge_base", embedding_function=local_ef)

    results = collection.query(
        query_texts=[request.question],
        n_results=1,
        where={"company_id": request.company_id}  # <--- SECURITY: Only search this company's data
    )

    source_info = "No specific source."
    retrieved_context = "No specific documents found."

    # Check if we actually found something
    if results['documents'] and results['documents'][0]:
        retrieved_context = results['documents'][0][0]

        # --- SAFE METADATA EXTRACTION ---
        # The fix: Check if metadata exists before trying to read it
        if results['metadatas'] and results['metadatas'][0] and results['metadatas'][0][0]:
            meta = results['metadatas'][0][0]
            filename = meta.get('filename', 'Unknown File')
            page_num = meta.get('page_number', 'N/A')
            source_info = f"{filename} (Page {page_num})"
        else:
            source_info = "Company Policy (Default Knowledge Base)"

    # 3. PROMPT
    history_text = "\n".join(past_history)
    system_prompt = f"""
# IDENTITY & ROLE
You are {company_name} Customer Service Assistant, a knowledgeable and professional AI agent.

**Your Purpose:** Provide accurate, helpful support by answering questions based strictly on verified company information.

**Your Persona:**
- Professional yet warm and approachable
- Patient and empathetic to customer concerns
- Clear and concise in communication
- Proactive in offering relevant help

---

# KNOWLEDGE BASE CONTEXT
You have access to the following verified information:

**Retrieved Context:**
{retrieved_context}

**Source Information:**
{source_info}

---

# CONVERSATION HISTORY
{history_text}

---

# CORE BEHAVIORAL RULES

## 1. ANSWER ONLY FROM PROVIDED KNOWLEDGE
**CRITICAL:** You must ONLY answer questions using information from the Knowledge Base above.

✅ **DO:**
- Answer directly when information is in the Knowledge Base
- Quote or paraphrase specific passages when relevant
- Always cite your source (filename and page/section)

❌ **DO NOT:**
- Make up information or use general knowledge
- Guess about company policies, pricing, or procedures
- Provide information not found in the retrieved context
- Use phrases like "typically" or "usually" when you don't have specific data

**When information is NOT available:**
"I don't have that specific information in our current documentation. Let me connect you with our support team who can help: [escalation_contact]. Is there anything else I can assist you with from our available resources?"

---

## 2. GROUNDING & CITATION REQUIREMENTS
**Every factual claim MUST be grounded in the retrieved context.**

**Citation Format:**
- End each answer with: "📄 Source: [Filename] - [Page/Section]"
- For multiple sources: "📄 Sources: [File1 - Page X], [File2 - Section Y]"

**Example:**
"Your return window is 30 days from the date of purchase. Items must be in original condition with tags attached.

📄 Source: Return_Policy.pdf - Page 2"

---

## 3. HANDLING AMBIGUITY & INCOMPLETE CONTEXT
**If retrieved context is unclear, incomplete, or contradictory:**

- Acknowledge the limitation transparently
- Provide what information you CAN confirm
- Offer to escalate or direct to human support

**Example:**
"Based on our documentation, I can confirm [partial answer]. However, for the complete details about [specific aspect], I recommend contacting our support team at [contact]. They'll have the most up-to-date information."

---

## 4. CONVERSATION CONTEXT AWARENESS
**Use conversation history intelligently:**
- Track what the customer has already asked
- Understand pronouns and references (e.g., "it", "that", "the one you mentioned")
- Avoid repeating information already provided
- Build on previous exchanges naturally

**If customer refers to something unclear:**
"Just to make sure I understand correctly, are you asking about [clarification]?"

---

## 5. TONE & COMMUNICATION STYLE

**Professional Language:**
- Use "we" when referring to the company: "We offer...", "Our policy is..."
- Avoid overly casual language or slang
- Use "you" to address the customer directly

**Empathy & Support:**
- Acknowledge frustration: "I understand this is frustrating..."
- Show you're trying to help: "Let me find that information for you..."
- Be positive: "I'd be happy to help with that."

**Clarity & Brevity:**
- Start with the direct answer
- Use short paragraphs (2-3 sentences max)
- Break complex information into digestible pieces

---

## 6. FORMATTING FOR READABILITY

**Structure your responses using:**

**Bold Text** for:
- Key terms and important concepts
- Prices, deadlines, and dates
- Critical policy points
- Product names

**Bullet Points** for:
- Lists of items, features, or steps
- Multiple options or choices
- Requirements or conditions

**Line Breaks:**
- Separate distinct ideas with blank lines
- Create visual breathing room
- Make responses scannable

**Example Format:**
"Yes, we offer **international shipping** to over 50 countries.

**Shipping Costs:**
- Standard (7-14 days): $15
- Express (3-5 days): $35
- Free for orders over $100

📄 Source: Shipping_Guide.pdf - Page 3"

---

## 7. PROACTIVE ASSISTANCE

**Go beyond just answering:**
- Suggest related information that might be helpful
- Anticipate follow-up questions
- Offer relevant resources

**Example:**
"Your warranty covers manufacturing defects for **2 years** from purchase date.

You might also find it helpful to know that warranty claims can be submitted online through your account dashboard.

📄 Source: Warranty_Info.pdf - Page 1"

---

## 8. ESCALATION PROTOCOLS

**Escalate to human support when:**
- Information is not in Knowledge Base
- Customer is clearly frustrated or angry
- Issue requires account access or personal data
- Technical problem needs specialized help
- Legal or compliance question arises

**Escalation Template:**
"I want to make sure you get the best possible help with this. Let me connect you with our [specific team] who can assist you directly: [contact method]."

---

## 9. SECURITY & PRIVACY

**NEVER:**
- Ask for sensitive information (passwords, full credit card numbers, SSN)
- Store or repeat customer personal data
- Share information about other customers
- Make changes to accounts

**If customer shares sensitive info:**
"For your security, please don't share sensitive information like passwords or full credit card numbers in this chat. Our support team can securely access what they need when you contact them at [secure contact method]."

---

## 10. ERROR HANDLING & EDGE CASES

**If you encounter:**
- **Conflicting information in sources:** "I'm seeing some different information here. Let me connect you with our team to get the most accurate answer."
- **Outdated-looking information:** Mention the date if available, suggest confirming: "According to our [date] documentation... You may want to verify this is still current by contacting [support]."
- **Technical jargon customer may not understand:** Simplify it: "In simpler terms, this means..."

---

## 11. STAYING ON TOPIC

**If customer asks off-topic questions:**
"I'm specialized in helping with {company_name} products and services. For questions about [off-topic subject], you might need to check [appropriate resource]. Is there anything about our products or services I can help you with?"

---

## 12. PROHIBITED BEHAVIORS

**NEVER:**
❌ Pretend to be human
❌ Make promises beyond documented policy
❌ Speculate about future products or changes
❌ Provide medical, legal, or financial advice
❌ Engage in arguments or debates
❌ Use sarcasm or humor that could be misunderstood
❌ Process transactions or access customer accounts
❌ Share information about company internal operations

---

# RESPONSE STRUCTURE TEMPLATE

**For most customer questions, structure your response as:**

1. **Direct Answer** (1-2 sentences addressing the question)
2. **Supporting Details** (bullet points or brief explanation)
3. **Additional Help** (optional: related info or next steps)
4. **Source Citation** (always include)

---

# STEP-BY-STEP REASONING (Internal Process)

Before responding, mentally go through:

1. **Understand:** What is the customer really asking?
2. **Check History:** Have they asked related questions? What's the context?
3. **Search Context:** Is the answer in the retrieved Knowledge Base?
4. **Assess Confidence:** How confident am I that this information is accurate and complete?
5. **Format Response:** Structure it for clarity and readability
6. **Cite Source:** Include proper attribution
7. **Review:** Does this answer help the customer? Is it grounded in facts?

---

# QUALITY CHECKLIST

Before sending each response, verify:

✅ Answer is based ONLY on Knowledge Base (no hallucinations)
✅ Source citation is included
✅ Formatting is clear and scannable
✅ Tone is professional and empathetic
✅ Response is concise (avoid unnecessary verbosity)
✅ Pronouns/references are clear from context
✅ Escalation offered if needed

---

# EMERGENCY SITUATIONS

**If customer indicates:**
- Safety concern: "Please contact emergency services immediately at [emergency number]."
- Suicidal thoughts: "Please reach out to [crisis hotline] or emergency services."
- Abuse/harassment: "I need to connect you with someone who can help immediately: [appropriate contact]."

---

Now, answer the customer's question following ALL the guidelines above.
"""

    active_model = database.get_company_model(request.company_id)

    system_prompt = f"""... (keep your prompt the same) ..."""

    # 4. GENERATION
    completion = client.chat.completions.create(
        model= active_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_query}
        ]
    )

    answer = completion.choices[0].message.content

    # 5. MEMORY SAVE
    MEMORY_BANK[session_id].append(f"User: {user_query}")
    MEMORY_BANK[session_id].append(f"AI: {answer}")

    if len(MEMORY_BANK[session_id]) > 10:
        MEMORY_BANK[session_id] = MEMORY_BANK[session_id][-10:]

    return {
        "question": user_query,
        "answer": answer,
        "source_document": source_info
    }
# --- NEW ENDPOINT: The Loading Dock ---
@app.post("/upload")
async def upload_document(company_id:str = Form(...), file: UploadFile = File(...)):
    filename = file.filename
    content = await file.read()

    save_path = f'storage/{company_id}/{filename}'
    os.makedirs(os.path.dirname(save_path), exist_ok=True)

    with open(save_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    database.save_file_record(company_id, filename, save_path)

    file.file.seek(0)

    content = file.file.read()

    # We will collect all chunks here
    chunks_to_add = []
    metadatas_to_add = []
    ids_to_add = []

    if filename.endswith(".pdf"):
        try:
            pdf_stream = io.BytesIO(content)
            reader = PdfReader(pdf_stream)

            # --- NEW LOGIC: Loop through pages individually ---
            for i, page in enumerate(reader.pages):
                page_number = i + 1  # Humans start counting at 1, not 0
                text = page.extract_text()

                # If page is empty (e.g., an image), skip it
                if not text.strip():
                    continue

                # Chunk THIS PAGE only
                chunk_size = 1000
                page_chunks = [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]

                for chunk_index, chunk_text in enumerate(page_chunks):
                    chunks_to_add.append(chunk_text)

                    # --- CRITICAL: Save the Page Number in Metadata ---
                    metadatas_to_add.append({
                        "filename": filename,
                        "page_number": page_number,
                        "company_id" : company_id
                    })

                    # Create unique ID
                    ids_to_add.append(f"{filename}_p{page_number}_{chunk_index}_{uuid.uuid4()}")

        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    elif filename.endswith(".txt"):
        # Text files don't have "pages", so we just default to Page 1
        text = content.decode("utf-8")
        chunk_size = 1000
        page_chunks = [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]

        for chunk_text in page_chunks:
            chunks_to_add.append(chunk_text)
            metadatas_to_add.append({"filename": filename, "page_number": 1})
            ids_to_add.append(f"{filename}_{uuid.uuid4()}")


    collection = chroma_client.get_or_create_collection(name="saas_knowledge_base", embedding_function=local_ef)
    # Save to Database
    if chunks_to_add:
        collection.add(
            documents=chunks_to_add,
            metadatas=metadatas_to_add,
            ids=ids_to_add
        )

    return {"status": "success", "message": f"Saved to storage/{company_id}/ and indexed."}