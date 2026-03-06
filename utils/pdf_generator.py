"""
PDF Generator Utility
Generates a simple PDF report for demo assessment email attachments using Playwright.
"""

from playwright.async_api import async_playwright

async def generate_demo_pdf():
    """
    Generate a simple 'Hello from Playwright' PDF document using a headless browser.

    Returns:
        bytes: The PDF file content as bytes, ready for email attachment.
    """
    html_content = """
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body { font-family: Helvetica, Arial, sans-serif; text-align: center; padding-top: 50px; }
            h1 { font-size: 24pt; font-weight: normal; color: #333; }
        </style>
    </head>
    <body>
        <h1>Hello</h1>
    </body>
    </html>
    """

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)
        # Generate the PDF with generic A4 formatting
        pdf_bytes = await page.pdf(
            format="A4",
            margin={"top": "20px", "bottom": "20px", "left": "20px", "right": "20px"}
        )
        await browser.close()
        
    return pdf_bytes
