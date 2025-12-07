import chromadb

# 1. CONNECT to the existing database
# We point to the SAME folder that main.py uses
print("--- Connecting to Brain ---")
client = chromadb.PersistentClient(path="./chroma_db")
collection = client.get_collection("company_knowledge_base")


def list_documents():
    """Lists all files currently inside the AI's brain."""
    # We ask for all metadata (where we stored filenames)
    data = collection.get()

    if not data['ids']:
        print("\n[EMPTY] The database is empty.")
        return

    # Extract unique filenames from the metadata
    # Metadata looks like: [{'filename': 'valve.pdf'}, {'filename': 'valve.pdf'}]
    seen_files = set()
    total_chunks = len(data['ids'])

    for meta in data['metadatas']:
        if meta and 'filename' in meta:
            seen_files.add(meta['filename'])

    print(f"\n--- DATABASE STATUS ---")
    print(f"Total Chunks (Snippets): {total_chunks}")
    print(f"Unique Files Learned:")
    for file in seen_files:
        print(f" - {file}")
    print("-----------------------")


def delete_file(filename_to_delete):
    """Removes a specific file from the AI's brain."""
    # ChromaDB lets us delete where metadata matches
    print(f"\nAttempting to delete: {filename_to_delete}...")

    try:
        collection.delete(
            where={"filename": filename_to_delete}
        )
        print("✅ Success! Memory wiped.")
    except Exception as e:
        print(f"❌ Error: {e}")


# --- SIMPLE MENU SYSTEM ---
while True:
    print("\nADMIN MENU:")
    print("1. List all files")
    print("2. Delete a file")
    print("3. Exit")
    choice = input("Select an option (1-3): ")

    if choice == "1":
        list_documents()
    elif choice == "2":
        name = input("Enter exact filename to delete (e.g., valve.pdf): ")
        delete_file(name)
    elif choice == "3":
        break
    else:
        print("Invalid choice.")