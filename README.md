
# Tesseract OCR and LibreOffice Installation Guide

This guide provides step-by-step instructions to install **Tesseract OCR** and **LibreOffice** on both **macOS** and **Windows** platforms.

---

## 📦 Tesseract OCR Installation

### macOS

1. **Install Homebrew** if not already installed:  
   ```bash
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```

2. **Install Tesseract**:  
   ```bash
   brew install tesseract
   ```

3. **Verify Installation**:  
   ```bash
   tesseract --version
   ```

4. *(Optional)* Install additional language packs:  
   ```bash
   brew install tesseract-lang
   ```

---

### Windows

1. **Download the installer** from:  
   [https://github.com/UB-Mannheim/tesseract/wiki](https://github.com/UB-Mannheim/tesseract/wiki)

2. Choose the latest version under "Tesseract at UB Mannheim".

3. Run the installer and complete the setup.

4. Note the install path (usually `C:\Program Files\Tesseract-OCR`).

5. **Add Tesseract to PATH**:
   - Search "Environment Variables" in Start Menu.
   - Click "Environment Variables" > Edit `PATH` under System Variables.
   - Add: `C:\Program Files\Tesseract-OCR`

6. **Verify Installation**:  
   ```bash
   tesseract --version
   ```

---

## 🖨️ LibreOffice Installation

### macOS

1. Download from:  
   [https://www.libreoffice.org/download/download/](https://www.libreoffice.org/download/download/)

2. Open the `.dmg` file and drag LibreOffice into **Applications**.

3. *(Optional)* Install a language pack if needed.

4. Run LibreOffice once manually to finish setup.

5. Enable terminal access:
   ```bash
   sudo ln -s /Applications/LibreOffice.app/Contents/MacOS/soffice /usr/local/bin/soffice
   ```

6. Test:
   ```bash
   soffice --version
   ```

---

### Windows

1. Download from:  
   [https://www.libreoffice.org/download/download/](https://www.libreoffice.org/download/download/)

2. Run the `.msi` installer and follow the setup.

3. *(Optional)* Install the language pack.

4. Add LibreOffice to PATH (usually `C:\Program Files\LibreOffice\program`).

5. Test:
   ```bash
   soffice --version
   ```

---

You are now ready to use **Tesseract** and **LibreOffice** for OCR and DOCX → PDF conversions on both macOS and Windows!




# Run Project:

1. cd atv:  

2. pip install uv

3. uv add requirements.txt

4. uv run app.py

5. Test:

6. Build Update Version

Use the following command to build the update version:

```bash
uv run flask --app update-version update.version



