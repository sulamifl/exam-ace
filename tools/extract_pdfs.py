import fitz
import glob
import os

pdf_dir = "C:/Users/User/.gemini/antigravity-ide/brain/4b59ec7e-750e-475c-8eee-fc25118782e4/.user_uploaded/"
pdfs = glob.glob(pdf_dir + "*.pdf")

for pdf in pdfs:
    doc = fitz.open(pdf)
    text = ""
    for page in doc:
        text += page.get_text()
    
    # Save the text to a file to inspect
    base = os.path.basename(pdf)
    with open(f"tools/pdf_{base}.txt", "w", encoding="utf-8") as f:
        f.write(text)
    
    print(f"Extracted {base}. First 100 chars: {text[:100].replace(chr(10), ' ')}")
