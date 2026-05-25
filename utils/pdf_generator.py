"""
PDF Generator Utility
Generates a simple PDF report for demo assessment email attachments using Playwright.
"""

from playwright.async_api import async_playwright

async def generate_demo_pdf(app, results, uoc_code, demo_session_id, base_url=None, email=None):
    """
    Generate a formatted Assessment Report PDF document using a headless browser.

    Args:
        app: The Flask app context for rendering templates.
        results: Dictionary containing the evaluation data.
        uoc_code: String representing the Unit of Competency code.
        demo_session_id: UUID of the demo session.
        base_url: Optional base URL for absolute links (e.g. from request.host_url).
        email: Optional user email to pre-fill registration.

    Returns:
        bytes: The PDF file content as bytes, ready for email attachment.
    """
    from flask import render_template
    import datetime

    # Render the Jinja2 template into an HTML string
    with app.app_context():
        html_content = render_template(
            "demo_pdf_report.html",
            results=results,
            uoc_code=uoc_code,
            demo_session_id=demo_session_id,
            base_url=base_url or "",
            email=email or "",
            date=datetime.datetime.now().strftime("%Y-%m-%d")
        )

    # Launch Playwright to generate the PDF from HTML
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)
        
        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
            await page.wait_for_selector(".chart-image", timeout=10000)
        except Exception as e:
            import logging
            logging.warning(f"Wait for charts timed out or failed: {e}")
            await page.wait_for_timeout(2000)

        # Generate the PDF with generic A4 formatting
        pdf_bytes = await page.pdf(
            format="A4",
            landscape=True,
            margin={"top": "20px", "bottom": "20px", "left": "20px", "right": "20px"},
            print_background=True  # Important to show background colors like badges
        )
        await browser.close()
        
    return pdf_bytes

async def generate_full_pdf(app, results, uoc_code):
    """
    Generate a formatted Assessment Report PDF document using a headless browser for the full validation.

    Args:
        app: The Flask app context for rendering templates.
        results: Dictionary containing the evaluation data in the combined (flat) format.
        uoc_code: String representing the Unit of Competency code.

    Returns:
        bytes: The PDF file content as bytes, ready for email attachment.
    """
    from flask import render_template
    import datetime

    # Render the Jinja2 template into an HTML string
    with app.app_context():
        html_content = render_template(
            "assessment_pdf_report.html",
            results=results,
            uoc_code=uoc_code,
            date=datetime.datetime.now().strftime("%Y-%m-%d")
        )

    # Launch Playwright to generate the PDF from HTML
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)
        
        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
            await page.wait_for_selector(".chart-image", timeout=10000)
        except Exception as e:
            import logging
            logging.warning(f"Wait for charts timed out or failed: {e}")
            await page.wait_for_timeout(2000)

        # Generate the PDF with generic A4 formatting
        pdf_bytes = await page.pdf(
            format="A4",
            landscape=True,
            margin={"top": "20px", "bottom": "20px", "left": "20px", "right": "20px"},
            print_background=True 
        )
        await browser.close()
        
    return pdf_bytes
