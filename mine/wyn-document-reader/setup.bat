@echo off
python -m pip install python-docx python-pptx openpyxl lxml defusedxml pymupdf pymupdf4llm "markitdown[pdf]"
exit /b %errorlevel%
