import sqlite3
import uuid


DB_NAME = "saas_platform.db"


def init_db():
    """Creates the tables if they don't exist."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    # Create Table: Companies
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS companies (
            id TEXT PRIMARY KEY,
            name TEXT UNIQUE,
            password TEXT,
            selected_model TEXT DEFAULT 'amazon/nova-2-lite-v1:free'
        )
    ''')

    # Create Table: Uploaded Files (To track what files belong to whom)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS files (
            id TEXT PRIMARY KEY,
            company_id TEXT,
            filename TEXT,
            filepath TEXT,
            upload_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(company_id) REFERENCES companies(id)
        )
    ''')

    conn.commit()
    conn.close()
    print("--- Database Initialized ---")


def create_company(name, password):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    company_id = str(uuid.uuid4())
    try:
        cursor.execute("INSERT INTO companies (id, name, password) VALUES (?, ?, ?)",
                       (company_id, name, password))
        conn.commit()
        return company_id
    except sqlite3.IntegrityError:
        return None  # Company name already taken
    finally:
        conn.close()


def get_company(name, password):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, selected_model FROM companies WHERE name=? AND password=?", (name, password))
    company = cursor.fetchone()
    conn.close()
    return company  # Returns (id, name, model) or None


def save_file_record(company_id, filename, filepath):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("INSERT INTO files (id, company_id, filename, filepath) VALUES (?, ?, ?, ?)",
                   (str(uuid.uuid4()), company_id, filename, filepath))
    conn.commit()
    conn.close()


# Run initialization immediately when imported
init_db()


# --- NEW FUNCTIONS FOR ADMIN UPDATE ---

def update_company_model(company_id, model_name):
    """Updates the preferred AI model for a specific company."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("UPDATE companies SET selected_model = ? WHERE id = ?", (model_name, company_id))
    conn.commit()
    conn.close()

def delete_file_record(company_id, filename):
    """Removes a file from the SQL record."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM files WHERE company_id = ? AND filename = ?", (company_id, filename))
    conn.commit()
    conn.close()

def get_company_model(company_id):
    """Fetches the preferred model for a company."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT selected_model FROM companies WHERE id = ?", (company_id,))
    result = cursor.fetchone()
    conn.close()
    return result[0] if result else "google/gemini-2.0-flash-exp:free"